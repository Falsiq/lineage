"""Core public model vocabulary."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AuthorKind(StrEnum):
    HUMAN = "human"
    AGENT = "agent"
    CONSOLIDATOR = "consolidator"


class Risk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class GateVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"
    WAIVED = "waived"


class RecordEnvelope(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)

    id: str = Field(min_length=26, max_length=26)
    ts: str
    kind: str
    actor: str
    digest: str


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_ids: list[str] = Field(default_factory=list)
    step_ids: list[str] = Field(default_factory=list)
    record_ids: list[str] = Field(default_factory=list)
    failure_digest: str | None = None


class ExpectedEffect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str
    direction: Literal["up", "down"]
    scope_keys: list[str] = Field(default_factory=list)


JsonObject = dict[str, Any]
