"""Deterministic typed structural diff algorithms."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from lineage.canonical import canonical_json
from lineage.profiles import ParsedContent, Profile


def typed_diff(
    before: ParsedContent,
    after: ParsedContent,
    profile: Profile | None = None,
) -> dict[str, Any]:
    if before.profile != after.profile:
        raise ValueError("cannot diff content parsed with different profiles")
    if before.profile_digest != after.profile_digest:
        raise ValueError("cannot diff content parsed with different profile versions")
    fields: dict[str, Any] = {}
    all_fields = sorted(set(before.normalized) | set(after.normalized))
    for name in all_fields:
        field_type = None
        if field_type is None and profile is not None and name in profile.fields:
            field_type = profile.fields[name].type
        if field_type is None:
            field_type = before.field_types.get(name) or after.field_types.get(name)
        if field_type is None:
            field_type = _infer_type(before.normalized.get(name), after.normalized.get(name))
        change = _diff_field(
            field_type,
            before.normalized.get(name),
            after.normalized.get(name),
        )
        if change:
            fields[name] = change
    return {
        "profile": before.profile,
        "profile_digest": before.profile_digest,
        "before_structural_digest": before.structural_digest,
        "after_structural_digest": after.structural_digest,
        "degraded": before.degraded or after.degraded,
        "cosmetic_only": not fields and before.structural_digest == after.structural_digest,
        "fields": fields,
        "paths": sorted(fields),
    }


def _infer_type(before: Any, after: Any) -> str:
    candidate = before if before is not None else after
    if isinstance(candidate, list):
        return "seq"
    if isinstance(candidate, str):
        return "prose"
    return "scalar"


def _diff_field(field_type: str, before: Any, after: Any) -> dict[str, Any] | None:
    if before == after:
        return None
    if field_type == "scalar":
        return {"type": "scalar", "before": before, "after": after, "changed": True}
    if field_type == "set":
        before_map = {_key(value): value for value in before or []}
        after_map = {_key(value): value for value in after or []}
        return {
            "type": "set",
            "added": [after_map[key] for key in sorted(after_map.keys() - before_map.keys())],
            "removed": [before_map[key] for key in sorted(before_map.keys() - after_map.keys())],
        }
    if field_type == "seq":
        return _diff_sequence(before or [], after or [])
    if field_type == "prose":
        return _diff_prose(before or "", after or "")
    raise ValueError(f"unsupported field type: {field_type}")


def _diff_sequence(before: list[Any], after: list[Any]) -> dict[str, Any]:
    if len(before) == len(after):
        if sorted(map(_key, before)) == sorted(map(_key, after)):
            positions = {_key(value): index for index, value in enumerate(after)}
            moved = [
                {"from": index, "to": positions[_key(value)], "value": value}
                for index, value in enumerate(before)
                if positions[_key(value)] != index
            ]
            return {
                "type": "seq",
                "inserted": [],
                "removed": [],
                "moved": moved,
                "edited": [],
            }
        edited = [
            {"index": index, "before": old, "after": new}
            for index, (old, new) in enumerate(zip(before, after, strict=True))
            if old != new
        ]
        return {
            "type": "seq",
            "inserted": [],
            "removed": [],
            "moved": [],
            "edited": edited,
        }
    matcher = SequenceMatcher(a=list(map(_key, before)), b=list(map(_key, after)), autojunk=False)
    inserted: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    edited: list[dict[str, Any]] = []
    for operation, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if operation == "equal":
            continue
        if operation == "replace" and old_end - old_start == new_end - new_start:
            edited.extend(
                {
                    "index": old_index,
                    "before": before[old_index],
                    "after": after[new_index],
                }
                for old_index, new_index in zip(
                    range(old_start, old_end), range(new_start, new_end), strict=True
                )
            )
            continue
        removed.extend(
            {"index": index, "value": before[index]} for index in range(old_start, old_end)
        )
        inserted.extend(
            {"index": index, "value": after[index]} for index in range(new_start, new_end)
        )
    return {
        "type": "seq",
        "inserted": inserted,
        "removed": removed,
        "moved": [],
        "edited": edited,
    }


def _diff_prose(before: str, after: str) -> dict[str, Any]:
    old_paragraphs = before.split("\n\n") if before else []
    new_paragraphs = after.split("\n\n") if after else []
    changed: list[dict[str, Any]] = []
    inserted: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    matcher = SequenceMatcher(a=old_paragraphs, b=new_paragraphs, autojunk=False)
    for operation, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if operation == "equal":
            continue
        if operation == "replace" and old_end - old_start == new_end - new_start:
            for old_index, new_index in zip(
                range(old_start, old_end), range(new_start, new_end), strict=True
            ):
                old = old_paragraphs[old_index]
                new = new_paragraphs[new_index]
                words = SequenceMatcher(a=old.split(), b=new.split(), autojunk=False)
                removed_words: list[str] = []
                added_words: list[str] = []
                for word_op, i1, i2, j1, j2 in words.get_opcodes():
                    if word_op in {"replace", "delete"}:
                        removed_words.extend(old.split()[i1:i2])
                    if word_op in {"replace", "insert"}:
                        added_words.extend(new.split()[j1:j2])
                changed.append(
                    {
                        "index": old_index,
                        "before": old,
                        "after": new,
                        "removed_words": removed_words,
                        "added_words": added_words,
                    }
                )
            continue
        removed.extend(
            {"index": index, "value": old_paragraphs[index]} for index in range(old_start, old_end)
        )
        inserted.extend(
            {"index": index, "value": new_paragraphs[index]} for index in range(new_start, new_end)
        )
    return {
        "type": "prose",
        "changed_paragraphs": changed,
        "inserted_paragraphs": inserted,
        "removed_paragraphs": removed,
    }


def _key(value: Any) -> str:
    return canonical_json(value).decode()
