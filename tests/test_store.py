from __future__ import annotations

import json
from pathlib import Path

import pytest

from lineage.canonical import digest_bytes
from lineage.models import AuthorKind
from lineage.store import IntegrityError, LineageStore


def test_blob_is_content_addressed_and_immutable(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    first = store.put_blob(b"same content")
    second = store.put_blob(b"same content")

    assert first == second == digest_bytes(b"same content")
    assert store.get_blob(first) == b"same content"
    assert len(list((tmp_path / "blobs" / "sha256").iterdir())) == 1


def test_artifact_version_history_and_verify(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    store.add_artifact("skill:invoice-review", "skill", "team:finance", actor="human:ada")
    root = store.add_version(
        "skill:invoice-review",
        b"root",
        parents=[],
        authored_by="human:ada",
        author_kind=AuthorKind.HUMAN,
        structural_digest=digest_bytes(b"root-structure"),
    )
    child = store.add_version(
        "skill:invoice-review",
        b"child",
        parents=[root["content_digest"]],
        authored_by="agent:builder",
        author_kind=AuthorKind.AGENT,
        structural_digest=digest_bytes(b"child-structure"),
    )

    assert [record["content_digest"] for record in store.history("skill:invoice-review")] == [
        root["content_digest"],
        child["content_digest"],
    ]
    assert store.verify() == []


def test_version_rejects_missing_parent_without_partial_write(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    store.add_artifact("prompt:welcome", "prompt", "team:product", actor="human:ada")
    before = (tmp_path / "ledger.jsonl").read_bytes()

    with pytest.raises(IntegrityError, match="unknown parent"):
        store.add_version(
            "prompt:welcome",
            b"hello",
            parents=["sha256:" + "0" * 64],
            authored_by="human:ada",
            author_kind=AuthorKind.HUMAN,
            structural_digest=digest_bytes(b"hello"),
        )

    assert (tmp_path / "ledger.jsonl").read_bytes() == before


def test_reader_ignores_crash_truncated_final_line(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    store.add_artifact("policy:safe", "policy", "team:safety", actor="human:ada")
    with (tmp_path / "ledger.jsonl").open("ab") as ledger:
        ledger.write(b'{"id":"partial')

    recovered = LineageStore(tmp_path)

    assert [record["kind"] for record in recovered.records] == ["artifact"]


def test_reader_rejects_invalid_complete_line(tmp_path: Path) -> None:
    LineageStore.init(tmp_path)
    with (tmp_path / "ledger.jsonl").open("ab") as ledger:
        ledger.write(b'{"complete":true}\n')

    with pytest.raises(IntegrityError, match="invalid ledger record"):
        LineageStore(tmp_path)


def test_verify_detects_blob_tampering(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    store.add_artifact("template:mail", "template", "team:product", actor="human:ada")
    version = store.add_version(
        "template:mail",
        b"hello",
        parents=[],
        authored_by="human:ada",
        author_kind=AuthorKind.HUMAN,
        structural_digest=digest_bytes(b"hello"),
    )
    blob = tmp_path / version["body_ref"]
    blob.write_bytes(b"tampered")

    assert any("blob digest mismatch" in error for error in store.verify())


def test_change_feed_cursor_is_ordered_and_exclusive(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    first = store.add_artifact("checklist:deploy", "checklist", "ops", actor="human:ada")
    second = store.append("gate_alert", "lineage", {"gate": "behavioral", "pass_rate": 1.0})

    page = store.changes(after=first["id"])

    assert [item["id"] for item in page["records"]] == [second["id"]]
    assert page["cursor"] == second["id"]


def test_record_digest_covers_record_payload(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    record = store.append("gate_alert", "lineage", {"gate": "schema", "pass_rate": 1.0})
    stored = json.loads((tmp_path / "ledger.jsonl").read_text().strip())

    assert record == stored
    assert store.verify() == []


def test_verify_detects_channel_ancestry_and_target_errors(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)
    store.add_artifact("prompt:welcome", "prompt", "team:product", actor="human:ada")
    store.append(
        "channel_move",
        "human:ada",
        {
            "subject": "prompt:welcome",
            "channel": "stable",
            "from_digest": "sha256:" + "1" * 64,
            "to_digest": "sha256:" + "2" * 64,
            "reason": "initial",
            "authority": "human",
            "policy_digest": None,
            "canary": None,
        },
    )

    errors = store.verify()

    assert any("channel ancestry mismatch" in error for error in errors)
    assert any("invalid channel target" in error for error in errors)


def test_blob_lookup_rejects_path_traversal(tmp_path: Path) -> None:
    store = LineageStore.init(tmp_path)

    with pytest.raises(ValueError, match="invalid SHA-256"):
        store.get_blob("sha256:../../ledger.jsonl")
