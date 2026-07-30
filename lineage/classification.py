"""Table-driven classification of typed diff facts."""

from __future__ import annotations

from dataclasses import dataclass

from lineage.models import Risk
from lineage.profiles import Profile

_RISK_ORDER = {Risk.LOW: 0, Risk.MEDIUM: 1, Risk.HIGH: 2}


@dataclass(frozen=True)
class Classification:
    classes: list[str]
    risk: Risk
    rules_fired: list[str]
    profile_version: str

    def as_dict(self) -> dict[str, object]:
        return {
            "classes": self.classes,
            "risk": self.risk.value,
            "rules_fired": self.rules_fired,
            "profile_version": self.profile_version,
        }


def classify_diff(change: dict[str, object], profile: Profile) -> Classification:
    if change["profile_digest"] != profile.digest:
        raise ValueError("diff and profile digests do not match")
    if change["degraded"]:
        return Classification(
            classes=["unknown"],
            risk=Risk.HIGH,
            rules_fired=["structure.unknown"],
            profile_version=profile.digest,
        )
    findings: list[tuple[str, Risk, str]] = []
    fields = change["fields"]
    assert isinstance(fields, dict)
    for field_name, raw_detail in fields.items():
        detail = raw_detail
        assert isinstance(detail, dict)
        spec = profile.fields.get(field_name)
        semantics = spec.semantics if spec is not None else "instruction"
        if semantics in {"illustration", "activation"} and _has(detail, "added", "inserted"):
            findings.append(("additive", Risk.LOW, f"{field_name}.added"))
        if semantics == "capability":
            if detail.get("removed"):
                findings.append(("restrictive", Risk.MEDIUM, f"{field_name}.removed"))
            if detail.get("added"):
                findings.append(("permissive", Risk.HIGH, f"{field_name}.added"))
        elif semantics == "constraint":
            findings.append(("restrictive", Risk.HIGH, f"{field_name}.changed"))
        elif semantics in {"identity", "binding"}:
            findings.append(("binding_change", Risk.HIGH, f"{field_name}.changed"))
        elif semantics == "procedure":
            if detail.get("moved") and not any(
                detail.get(key) for key in ("inserted", "removed", "edited")
            ):
                findings.append(("refactor", Risk.LOW, f"{field_name}.moved"))
            else:
                findings.append(("corrective", Risk.MEDIUM, f"{field_name}.changed"))
        elif semantics == "instruction":
            findings.append(("unknown", Risk.MEDIUM, f"{field_name}.changed"))
    if not findings:
        findings.append(("cosmetic", Risk.LOW, "structure.cosmetic"))
    classes = sorted({finding[0] for finding in findings})
    rules = sorted({finding[2] for finding in findings})
    risk = max((finding[1] for finding in findings), key=_RISK_ORDER.__getitem__)
    return Classification(
        classes=classes,
        risk=risk,
        rules_fired=rules,
        profile_version=profile.digest,
    )


def _has(detail: dict[str, object], *names: str) -> bool:
    return any(detail.get(name) for name in names)
