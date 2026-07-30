"""Digest-pinned schema profiles and bounded artifact parsing."""

from __future__ import annotations

import json
import re
import tomllib
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

import yaml

from lineage.canonical import canonical_json, digest_bytes, digest_json

MAX_CONTENT_BYTES = 1_048_576
_SUPPORTED_TYPES = {"scalar", "set", "seq", "prose"}
_SUPPORTED_FORMATS = {"markdown+frontmatter", "json", "yaml", "toml", "text"}


@dataclass(frozen=True)
class FieldSpec:
    type: str
    semantics: str


@dataclass(frozen=True)
class Profile:
    name: str
    format: str
    fields: Mapping[str, FieldSpec]
    digest: str


@dataclass(frozen=True)
class ParsedContent:
    profile: str
    profile_digest: str
    normalized: dict[str, Any]
    structural_digest: str
    degraded: bool
    field_types: Mapping[str, str]


class ProfileRegistry:
    def __init__(self, profiles: Mapping[str, Profile]) -> None:
        self._profiles = dict(profiles)

    @classmethod
    def builtins(cls) -> ProfileRegistry:
        directory = files("lineage").joinpath("builtin_profiles")
        profiles: dict[str, Profile] = {}
        for resource in directory.iterdir():
            if resource.name.endswith(".toml"):
                profile = load_profile(resource.read_bytes())
                profiles[profile.name] = profile
        return cls(profiles)

    def __getitem__(self, name: str) -> Profile:
        try:
            return self._profiles[name]
        except KeyError as error:
            raise KeyError(f"unknown profile: {name}") from error

    def __iter__(self) -> Iterator[Profile]:
        return iter(self._profiles.values())

    def names(self) -> list[str]:
        return sorted(self._profiles)

    def add(self, profile: Profile) -> None:
        if profile.name in self._profiles:
            raise ValueError(f"profile already exists: {profile.name}")
        self._profiles[profile.name] = profile


def load_profile(data: bytes) -> Profile:
    if len(data) > MAX_CONTENT_BYTES:
        raise ValueError("profile exceeds maximum size")
    decoded = tomllib.loads(data.decode("utf-8"))
    name = decoded.get("name")
    format_name = decoded.get("format")
    raw_fields = decoded.get("fields")
    if not isinstance(name, str) or not name:
        raise ValueError("profile name must be a non-empty string")
    if format_name not in _SUPPORTED_FORMATS:
        raise ValueError(f"unsupported profile format: {format_name}")
    if not isinstance(raw_fields, dict) or not raw_fields:
        raise ValueError("profile must declare fields")
    declared: dict[str, FieldSpec] = {}
    for field_name, raw_spec in raw_fields.items():
        if not isinstance(raw_spec, dict):
            raise ValueError(f"invalid field declaration: {field_name}")
        field_type = raw_spec.get("type")
        semantics = raw_spec.get("semantics")
        if field_type not in _SUPPORTED_TYPES or not isinstance(semantics, str):
            raise ValueError(f"invalid field declaration: {field_name}")
        declared[field_name] = FieldSpec(type=field_type, semantics=semantics)
    return Profile(
        name=name,
        format=format_name,
        fields=declared,
        digest=digest_bytes(data),
    )


def parse_content(profile: Profile, body: bytes) -> ParsedContent:
    if len(body) > MAX_CONTENT_BYTES:
        raise ValueError("content exceeds maximum size")
    try:
        text = body.decode("utf-8")
        raw = _parse(profile.format, text)
        normalized = _normalize_fields(raw, profile)
        degraded = False
    except (UnicodeDecodeError, ValueError, TypeError, yaml.YAMLError, tomllib.TOMLDecodeError):
        text = body.decode("utf-8", errors="replace")
        normalized = {"body": _normalize_prose(text)}
        degraded = True
    structural_payload = {
        "degraded": degraded,
        "fields": normalized,
        "profile": profile.name,
    }
    return ParsedContent(
        profile=profile.name,
        profile_digest=profile.digest,
        normalized=normalized,
        structural_digest=digest_json(structural_payload),
        degraded=degraded,
        field_types={name: spec.type for name, spec in profile.fields.items()},
    )


def _parse(format_name: str, text: str) -> dict[str, Any]:
    if format_name == "json":
        result = json.loads(text)
    elif format_name == "yaml":
        result = yaml.safe_load(text)
    elif format_name == "toml":
        result = tomllib.loads(text)
    elif format_name == "markdown+frontmatter":
        result = _parse_frontmatter(text)
    elif format_name == "text":
        result = {"body": text}
    else:  # pragma: no cover - load_profile excludes it
        raise ValueError(f"unsupported format: {format_name}")
    if not isinstance(result, dict):
        raise ValueError("artifact root must be a mapping")
    return result


def _parse_frontmatter(text: str) -> dict[str, Any]:
    normalized_newlines = text.replace("\r\n", "\n")
    if not normalized_newlines.startswith("---\n"):
        return {"body": normalized_newlines}
    end = normalized_newlines.find("\n---", 4)
    if end < 0:
        raise ValueError("unterminated frontmatter")
    delimiter_end = end + len("\n---")
    if len(normalized_newlines) > delimiter_end and normalized_newlines[delimiter_end] != "\n":
        raise ValueError("invalid frontmatter delimiter")
    metadata = yaml.safe_load(normalized_newlines[4:end])
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ValueError("frontmatter must be a mapping")
    return {**metadata, "body": normalized_newlines[delimiter_end:].lstrip("\n")}


def _normalize_fields(raw: dict[str, Any], profile: Profile) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for name, spec in profile.fields.items():
        if name not in raw:
            continue
        value = raw[name]
        if spec.type == "scalar":
            if isinstance(value, (dict, list)):
                raise ValueError(f"{name} must be scalar")
            normalized[name] = _normalize_scalar(value)
        elif spec.type == "set":
            if not isinstance(value, list):
                raise ValueError(f"{name} must be a list")
            members = {_canonical_member(_normalize_tree(member)) for member in value}
            normalized[name] = [json.loads(member) for member in sorted(members)]
        elif spec.type == "seq":
            if not isinstance(value, list):
                raise ValueError(f"{name} must be a list")
            normalized[name] = [_normalize_tree(member) for member in value]
        elif spec.type == "prose":
            if not isinstance(value, str):
                raise ValueError(f"{name} must be text")
            normalized[name] = _normalize_prose(value)
    return normalized


def _normalize_scalar(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(unicodedata.normalize("NFKC", value).split())
    return value


def _normalize_tree(value: Any) -> Any:
    if isinstance(value, str):
        return _normalize_scalar(value)
    if isinstance(value, list):
        return [_normalize_tree(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize_tree(value[key]) for key in sorted(value)}
    return value


def _normalize_prose(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip()
    paragraphs = re.split(r"\n\s*\n", normalized)
    return "\n\n".join(" ".join(paragraph.split()) for paragraph in paragraphs if paragraph.strip())


def _canonical_member(value: Any) -> str:
    return canonical_json(value).decode()
