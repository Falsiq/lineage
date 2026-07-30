"""Admission policy and gate invariants."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field

from lineage.canonical import digest_json
from lineage.models import GateVerdict, Risk
from lineage.profiles import Profile


class GateError(RuntimeError):
    """Raised when a gate operation violates safety policy."""


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    forbidden_paths: list[str] = Field(default_factory=list)
    required_approvers: list[str] = Field(default_factory=list)
    capability_allowlist: list[str] = Field(default_factory=list)
    max_content_bytes: int = Field(default=1_048_576, ge=1, le=16_777_216)
    min_canary_runs: int = Field(default=20, ge=1)
    regression_epsilon: float = Field(default=0.02, ge=0)
    allow_policy_admission: bool = False
    guard_metrics: list[str] = Field(
        default_factory=lambda: ["step_failure_rate", "verification_fail"]
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def digest(self) -> str:
        payload = self.model_dump(exclude={"digest"}, mode="json")
        return digest_json(payload)


def required_gates(
    classification: dict[str, Any], change: dict[str, Any], profile: Profile
) -> list[str]:
    required = {"schema", "policy"}
    risk = Risk(classification["risk"])
    semantics = {
        profile.fields[path].semantics for path in change["paths"] if path in profile.fields
    }
    if risk in {Risk.MEDIUM, Risk.HIGH} or semantics & {
        "capability",
        "constraint",
        "procedure",
        "instruction",
    }:
        required.add("behavioral")
    if risk is Risk.HIGH or set(classification["classes"]) & {
        "permissive",
        "binding_change",
    }:
        required.add("review")
    return [gate for gate in ("schema", "policy", "behavioral", "review") if gate in required]


def validate_waiver(classification: dict[str, Any], waiver: dict[str, str] | None) -> None:
    if waiver is None or not waiver.get("by") or not waiver.get("reason"):
        raise GateError("waived gate requires an actor and reason")
    if set(classification["classes"]) & {"permissive", "binding_change"}:
        raise GateError("permissive and binding-change proposals cannot be waived")


__all__ = ["GateError", "GateVerdict", "Policy", "required_gates", "validate_waiver"]
