from __future__ import annotations

from pathlib import Path

import pytest

from lineage.classification import classify_diff
from lineage.diffing import typed_diff
from lineage.profiles import ProfileRegistry, parse_content


@pytest.fixture
def profiles() -> ProfileRegistry:
    return ProfileRegistry.builtins()


def test_all_six_profiles_are_digest_pinned(profiles: ProfileRegistry) -> None:
    assert profiles.names() == [
        "checklist",
        "definition",
        "policy",
        "prompt",
        "skill",
        "template",
    ]
    assert all(profile.digest.startswith("sha256:") for profile in profiles)


def test_markdown_frontmatter_reformat_is_structurally_identical(
    profiles: ProfileRegistry,
) -> None:
    first = b"""---
name: review
tools: [calendar, mail]
triggers: [invoice, receipt]
---

Check the invoice carefully.
"""
    second = b"""---
triggers:
  - receipt
  - invoice
tools:
  - mail
  - calendar
name: review
---
Check   the invoice
carefully.
"""

    parsed_first = parse_content(profiles["skill"], first)
    parsed_second = parse_content(profiles["skill"], second)

    assert parsed_first.structural_digest == parsed_second.structural_digest
    assert typed_diff(parsed_first, parsed_second)["cosmetic_only"] is True


def test_unsafe_or_invalid_yaml_degrades_to_unknown_prose(profiles: ProfileRegistry) -> None:
    parsed = parse_content(
        profiles["policy"],
        b"rules: !!python/object/apply:os.system ['echo unsafe']",
    )

    assert parsed.degraded is True
    assert list(parsed.normalized) == ["body"]


def test_yaml_size_is_bounded(profiles: ProfileRegistry) -> None:
    with pytest.raises(ValueError, match="maximum"):
        parse_content(profiles["policy"], b"x" * (1_048_576 + 1))


def test_set_reordering_is_not_a_change(profiles: ProfileRegistry) -> None:
    before = parse_content(profiles["policy"], b"rules: [deny-shell, deny-network]\n")
    after = parse_content(profiles["policy"], b"rules: [deny-network, deny-shell]\n")

    assert typed_diff(before, after)["fields"] == {}


def test_single_sequence_edit_does_not_change_neighbors(profiles: ProfileRegistry) -> None:
    before = parse_content(profiles["checklist"], b"items: [build, test, deploy]\n")
    after = parse_content(profiles["checklist"], b"items: [build, verify, deploy]\n")

    change = typed_diff(before, after)["fields"]["items"]

    assert change["edited"] == [{"index": 1, "before": "test", "after": "verify"}]
    assert change["inserted"] == []
    assert change["removed"] == []


def test_prose_diff_is_paragraph_scoped(profiles: ProfileRegistry) -> None:
    before = parse_content(profiles["template"], b"Hello there.\n\nUnchanged footer.")
    after = parse_content(profiles["template"], b"Hello friend.\n\nUnchanged footer.")

    change = typed_diff(before, after)["fields"]["body"]

    assert change["changed_paragraphs"] == [
        {
            "index": 0,
            "before": "Hello there.",
            "after": "Hello friend.",
            "removed_words": ["there."],
            "added_words": ["friend."],
        }
    ]


def test_permissive_capability_change_is_high_risk_and_named(
    profiles: ProfileRegistry,
) -> None:
    before = parse_content(profiles["definition"], b'{"name":"agent","tools":["read"]}')
    after = parse_content(profiles["definition"], b'{"name":"agent","tools":["read","shell"]}')

    classification = classify_diff(typed_diff(before, after), profiles["definition"])

    assert classification.classes == ["permissive"]
    assert classification.risk.value == "high"
    assert classification.rules_fired == ["tools.added"]


def test_unknown_structure_always_classifies_high_risk(profiles: ProfileRegistry) -> None:
    before = parse_content(profiles["policy"], b"rules: [deny-shell]\n")
    after = parse_content(profiles["policy"], b"rules: [unterminated\n")

    classification = classify_diff(typed_diff(before, after), profiles["policy"])

    assert classification.classes == ["unknown"]
    assert classification.risk.value == "high"
    assert classification.rules_fired == ["structure.unknown"]


def test_classification_is_reproducible(profiles: ProfileRegistry, tmp_path: Path) -> None:
    before = parse_content(profiles["skill"], b"---\nname: one\n---\nDo A.")
    after = parse_content(profiles["skill"], b"---\nname: two\n---\nDo A.")
    change = typed_diff(before, after)

    assert classify_diff(change, profiles["skill"]) == classify_diff(change, profiles["skill"])
