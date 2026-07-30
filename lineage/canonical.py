"""Canonical serialization and digest helpers."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> bytes:
    """Return the canonical UTF-8 JSON representation used for durable digests."""
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()


def digest_bytes(value: bytes) -> str:
    return f"sha256:{hashlib.sha256(value).hexdigest()}"


def digest_json(value: Any) -> str:
    return digest_bytes(canonical_json(value))


def require_digest(value: str) -> str:
    prefix, separator, hex_digest = value.partition(":")
    if (
        prefix != "sha256"
        or separator != ":"
        or len(hex_digest) != 64
        or any(character not in "0123456789abcdef" for character in hex_digest)
    ):
        raise ValueError(f"invalid SHA-256 digest: {value!r}")
    return value
