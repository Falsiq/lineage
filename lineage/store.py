"""Append-only ledger and immutable content-addressed blob storage."""

from __future__ import annotations

import os
import secrets
import tempfile
import threading
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from lineage.canonical import canonical_json, digest_bytes, digest_json, require_digest
from lineage.models import AuthorKind, RecordEnvelope

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class IntegrityError(RuntimeError):
    """Raised when durable state violates an integrity invariant."""


def _ulid() -> str:
    value = (int(time.time_ns() // 1_000_000) << 80) | secrets.randbits(80)
    encoded = []
    for _ in range(26):
        encoded.append(_CROCKFORD[value & 31])
        value >>= 5
    return "".join(reversed(encoded))


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class LineageStore:
    """Durable state boundary.

    Each mutation validates completely before one newline-terminated append. Indexes
    are reconstructed from validated records and are never authoritative.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self.ledger_path = self.root / "ledger.jsonl"
        self.blob_root = self.root / "blobs" / "sha256"
        if not self.ledger_path.is_file() or not self.blob_root.is_dir():
            raise IntegrityError(f"not an initialized Lineage store: {self.root}")
        self._lock = threading.RLock()
        self.records = self._read_records()
        self._reindex()

    @classmethod
    def init(cls, root: Path | str) -> LineageStore:
        target = Path(root)
        target.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            raise IntegrityError("state root must not be a symlink")
        blob_root = target / "blobs" / "sha256"
        blob_root.mkdir(parents=True, exist_ok=True)
        ledger_path = target / "ledger.jsonl"
        ledger_path.touch(exist_ok=True)
        return cls(target)

    def _read_records(self) -> list[dict[str, Any]]:
        data = self.ledger_path.read_bytes()
        complete = data if data.endswith(b"\n") else data.rpartition(b"\n")[0]
        if not complete:
            return []
        records: list[dict[str, Any]] = []
        import json

        for line_number, line in enumerate(complete.splitlines(), start=1):
            try:
                candidate = json.loads(line)
                envelope = RecordEnvelope.model_validate(candidate)
                expected = digest_json(
                    {key: value for key, value in candidate.items() if key != "digest"}
                )
                if envelope.digest != expected:
                    raise IntegrityError(f"record digest mismatch at line {line_number}")
            except (ValueError, TypeError, ValidationError) as error:
                raise IntegrityError(f"invalid ledger record at line {line_number}") from error
            records.append(candidate)
        return records

    def _reindex(self) -> None:
        self.by_id = {record["id"]: record for record in self.records}
        self.artifacts = {
            record["subject"]: record for record in self.records if record["kind"] == "artifact"
        }
        self.versions = {
            record["content_digest"]: record
            for record in self.records
            if record["kind"] == "version"
        }

    def append(self, kind: str, actor: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            record = {
                "id": _ulid(),
                "ts": _timestamp(),
                "kind": kind,
                "actor": actor,
                **payload,
            }
            if set(payload) & {"id", "ts", "kind", "actor", "digest"}:
                raise ValueError("record payload contains reserved envelope fields")
            record["digest"] = digest_json(record)
            encoded = canonical_json(record) + b"\n"
            descriptor = os.open(self.ledger_path, os.O_WRONLY | os.O_APPEND)
            try:
                written = os.write(descriptor, encoded)
                if written != len(encoded):
                    raise IntegrityError("short ledger append")
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            self.records.append(record)
            self._reindex()
            return record

    def put_blob(self, body: bytes) -> str:
        digest = digest_bytes(body)
        target = self._blob_path(digest)
        if target.exists():
            if target.read_bytes() != body:
                raise IntegrityError(f"digest collision at {digest}")
            return digest
        descriptor, temporary_name = tempfile.mkstemp(prefix=".blob-", dir=self.root)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, target)
            except FileExistsError:
                if target.read_bytes() != body:
                    raise IntegrityError(f"digest collision at {digest}") from None
        finally:
            temporary.unlink(missing_ok=True)
        return digest

    def _blob_path(self, digest: str) -> Path:
        require_digest(digest)
        return self.blob_root / digest.removeprefix("sha256:")

    def get_blob(self, digest: str) -> bytes:
        path = self._blob_path(digest)
        try:
            body = path.read_bytes()
        except FileNotFoundError as error:
            raise IntegrityError(f"missing blob: {digest}") from error
        if digest_bytes(body) != digest:
            raise IntegrityError(f"blob digest mismatch: {digest}")
        return body

    def add_artifact(self, subject: str, profile: str, owner: str, *, actor: str) -> dict[str, Any]:
        if ":" not in subject or subject.split(":", 1)[0] != profile:
            raise ValueError("subject must be '<profile>:<slug>'")
        if subject in self.artifacts:
            raise IntegrityError(f"artifact already exists: {subject}")
        return self.append(
            "artifact",
            actor,
            {
                "subject": subject,
                "profile": profile,
                "owner": owner,
                "created_by": actor,
            },
        )

    def add_version(
        self,
        subject: str,
        body: bytes,
        *,
        parents: list[str],
        authored_by: str,
        author_kind: AuthorKind,
        structural_digest: str,
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        if subject not in self.artifacts:
            raise IntegrityError(f"unknown artifact: {subject}")
        for parent in parents:
            if parent not in self.versions:
                raise IntegrityError(f"unknown parent: {parent}")
            if self.versions[parent]["subject"] != subject:
                raise IntegrityError(f"parent belongs to another subject: {parent}")
        subject_versions = self.history(subject)
        if bool(subject_versions) != bool(parents):
            raise IntegrityError("root must have no parents; later versions require a parent")
        content_digest = digest_bytes(body)
        existing = self.versions.get(content_digest)
        if existing is not None:
            if existing["subject"] != subject:
                raise IntegrityError("content digest is already registered to another subject")
            return existing
        self.put_blob(body)
        return self.append(
            "version",
            authored_by,
            {
                "subject": subject,
                "content_digest": content_digest,
                "parents": parents,
                "body_ref": f"blobs/sha256/{content_digest.removeprefix('sha256:')}",
                "structural_digest": require_digest(structural_digest),
                "provenance": {
                    "proposal_id": proposal_id,
                    "authored_by": authored_by,
                    "author_kind": author_kind.value,
                },
            },
        )

    def history(self, subject: str) -> list[dict[str, Any]]:
        return [
            record
            for record in self.records
            if record["kind"] == "version" and record["subject"] == subject
        ]

    def changes(self, *, after: str | None = None, limit: int = 100) -> dict[str, Any]:
        if limit < 1 or limit > 10_000:
            raise ValueError("limit must be between 1 and 10000")
        start = 0
        if after is not None:
            positions = [
                index for index, record in enumerate(self.records) if record["id"] == after
            ]
            if not positions:
                raise ValueError(f"unknown cursor: {after}")
            start = positions[0] + 1
        records = self.records[start : start + limit]
        cursor = records[-1]["id"] if records else after
        return {"records": records, "cursor": cursor}

    def find(self, kind: str, **criteria: Any) -> list[dict[str, Any]]:
        return [
            record
            for record in self.records
            if record["kind"] == kind
            and all(record.get(key) == value for key, value in criteria.items())
        ]

    def verify(self) -> list[str]:
        errors: list[str] = []
        seen_ids: set[str] = set()
        seen_versions: dict[str, dict[str, Any]] = {}
        channels: dict[tuple[str, str], str] = {}
        for index, record in enumerate(self.records, start=1):
            if record["id"] in seen_ids:
                errors.append(f"duplicate record id at line {index}: {record['id']}")
            seen_ids.add(record["id"])
            expected = digest_json({key: value for key, value in record.items() if key != "digest"})
            if record["digest"] != expected:
                errors.append(f"record digest mismatch at line {index}")
            if record["kind"] == "channel_move":
                key = (record["subject"], record["channel"])
                if record["from_digest"] != channels.get(key):
                    errors.append(f"channel ancestry mismatch at line {index}")
                target = seen_versions.get(record["to_digest"])
                if target is None or target["subject"] != record["subject"]:
                    errors.append(f"invalid channel target at line {index}")
                channels[key] = record["to_digest"]
            if record["kind"] != "version":
                continue
            digest = record["content_digest"]
            for parent in record["parents"]:
                if parent not in seen_versions:
                    errors.append(f"missing or forward parent {parent}")
                elif seen_versions[parent]["subject"] != record["subject"]:
                    errors.append(f"cross-subject parent {parent}")
            try:
                self.get_blob(digest)
            except IntegrityError as error:
                errors.append(str(error))
            seen_versions[digest] = record
        return errors

    def iter_records(self, kinds: Iterable[str] | None = None) -> Iterable[dict[str, Any]]:
        selected = set(kinds) if kinds is not None else None
        return (record for record in self.records if selected is None or record["kind"] in selected)
