"""Channel resolution, canary assignment, observations, and effects."""

from __future__ import annotations

import hashlib
import math
import statistics
from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from lineage.gates import Policy
from lineage.store import IntegrityError, LineageStore


class ResolutionError(RuntimeError):
    """Raised when a consumer asks for a non-resolvable channel."""


class PromotionError(RuntimeError):
    """Raised when rollout evidence does not authorize promotion."""


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str
    content_digest: str
    channel: str
    run_id: str = Field(min_length=1)
    assignment: Literal["canary", "control"]
    metrics: dict[str, float] = Field(default_factory=dict)
    outcome: Literal["ok", "error", "abandoned"]

    @field_validator("metrics")
    @classmethod
    def finite_metrics(cls, value: dict[str, float]) -> dict[str, float]:
        if any(isinstance(item, bool) or not math.isfinite(item) for item in value.values()):
            raise ValueError("observation metrics must be finite numbers")
        return value


class RolloutController:
    def __init__(self, store: LineageStore, policy: Policy) -> None:
        self.store = store
        self.policy = policy

    def set_channel(
        self,
        subject: str,
        channel: str,
        digest: str,
        *,
        actor: str,
        authority: Literal["human", "policy"] = "human",
        fraction: float | None = None,
        salt: str | None = None,
        reason: str = "manual",
    ) -> dict[str, Any]:
        self._require_subject_version(subject, digest)
        if authority == "policy" and not self.policy.allow_policy_admission:
            raise ResolutionError("policy channel authority is not enabled")
        canary: dict[str, Any] | None = None
        if channel == "canary":
            if self.channel_digest(subject, "stable") is None:
                raise ResolutionError("canary requires a stable channel")
            if fraction is None or not 0 < fraction < 1:
                raise ValueError("canary fraction must be between zero and one")
            if not salt:
                raise ValueError("canary salt must not be empty")
            canary = {"fraction": float(fraction), "salt": salt}
        elif fraction is not None or salt is not None:
            raise ValueError("fraction and salt are valid only for canary")
        previous = self.channel_digest(subject, channel)
        return self.store.append(
            "channel_move",
            actor,
            {
                "subject": subject,
                "channel": channel,
                "from_digest": previous,
                "to_digest": digest,
                "reason": "initial" if previous is None and reason == "manual" else reason,
                "authority": authority,
                "policy_digest": self.policy.digest if authority == "policy" else None,
                "canary": canary,
            },
        )

    def channel_move(self, subject: str, channel: str) -> dict[str, Any] | None:
        moves = self.store.find("channel_move", subject=subject, channel=channel)
        return moves[-1] if moves else None

    def channel_digest(self, subject: str, channel: str) -> str | None:
        move = self.channel_move(subject, channel)
        return move["to_digest"] if move is not None else None

    def resolve(self, subject: str, run_id: str, *, channel: str = "stable") -> dict[str, Any]:
        if channel == "draft":
            raise ResolutionError("draft versions are never resolvable")
        selected = self.channel_digest(subject, channel)
        if selected is None:
            raise ResolutionError(f"channel is not configured: {channel}")
        assignment = "control"
        effective_channel = channel
        token = None
        if channel == "stable":
            canary_move = self.channel_move(subject, "canary")
            if canary_move is not None and canary_move["canary"] is not None:
                token = _assignment_token(
                    canary_move["canary"]["salt"],
                    subject,
                    run_id,
                )
                threshold = int(canary_move["canary"]["fraction"] * (1 << 64))
                if int(token[:16], 16) < threshold:
                    assignment = "canary"
                    selected = canary_move["to_digest"]
                    effective_channel = "canary"
        self._require_subject_version(subject, selected)
        version = self._version(subject, selected)
        return {
            "subject": subject,
            "requested_channel": channel,
            "channel": effective_channel,
            "run_id": run_id,
            "assignment": assignment,
            "assignment_token": token,
            "digest": selected,
            "structural_digest": version["structural_digest"],
        }

    def observe(self, payload: dict[str, Any], *, actor: str) -> dict[str, Any]:
        observation = Observation.model_validate(payload)
        self._require_subject_version(observation.subject, observation.content_digest)
        record = self.store.append(
            "observation",
            actor,
            observation.model_dump(mode="json"),
        )
        if observation.channel == "canary":
            self._rollback_if_regressing(observation.subject, actor="lineage")
        return record

    def _campaign_observations(self, subject: str) -> list[dict[str, Any]]:
        active = self.channel_move(subject, "canary")
        if active is None:
            return []
        start = next(
            index for index, record in enumerate(self.store.records) if record["id"] == active["id"]
        )
        return [
            record
            for record in self.store.records[start + 1 :]
            if record["kind"] == "observation"
            and record["subject"] == subject
            and record["channel"] == "canary"
        ]

    def _arm_metrics(self, subject: str) -> dict[str, dict[str, list[float]]]:
        arms: dict[str, dict[str, list[float]]] = {
            "control": defaultdict(list),
            "canary": defaultdict(list),
        }
        for observation in self._campaign_observations(subject):
            for metric, value in observation["metrics"].items():
                arms[observation["assignment"]][metric].append(float(value))
        return arms

    def _regressions(self, subject: str) -> dict[str, float]:
        arms = self._arm_metrics(subject)
        regressions: dict[str, float] = {}
        for metric in self.policy.guard_metrics:
            control = arms["control"].get(metric, [])
            canary = arms["canary"].get(metric, [])
            if control and canary:
                delta = statistics.fmean(canary) - statistics.fmean(control)
                if delta > self.policy.regression_epsilon:
                    regressions[metric] = delta
        return regressions

    def _rollback_if_regressing(self, subject: str, *, actor: str) -> dict[str, Any] | None:
        active = self.channel_move(subject, "canary")
        if active is None or active["canary"] is None:
            return None
        regressions = self._regressions(subject)
        if not regressions:
            return None
        stable = self.channel_digest(subject, "stable")
        assert stable is not None
        return self.store.append(
            "channel_move",
            actor,
            {
                "subject": subject,
                "channel": "canary",
                "from_digest": active["to_digest"],
                "to_digest": stable,
                "reason": "rollback",
                "authority": "policy",
                "policy_digest": self.policy.digest,
                "canary": None,
                "regressions": regressions,
            },
        )

    def promote(
        self,
        subject: str,
        *,
        actor: str,
        authority: Literal["human", "policy"] = "human",
    ) -> dict[str, Any]:
        active = self.channel_move(subject, "canary")
        if active is None or active["canary"] is None:
            raise PromotionError("no active canary")
        if authority != "human" and not self.policy.allow_policy_admission:
            raise PromotionError("promotion requires human authority")
        observations = self._campaign_observations(subject)
        if len(observations) < self.policy.min_canary_runs:
            raise PromotionError(f"promotion requires {self.policy.min_canary_runs} observations")
        arms = {observation["assignment"] for observation in observations}
        if arms != {"canary", "control"}:
            raise PromotionError("promotion requires both canary and control observations")
        regressions = self._regressions(subject)
        if regressions:
            raise PromotionError(f"guard metric regression: {sorted(regressions)}")
        expected = self._expected_effect(active["to_digest"])
        if expected is not None:
            metric = expected["metric"]
            control = self._arm_metrics(subject)["control"].get(metric, [])
            canary = self._arm_metrics(subject)["canary"].get(metric, [])
            if not control or not canary:
                raise PromotionError(f"expected-effect metric is missing: {metric}")
            delta = statistics.fmean(canary) - statistics.fmean(control)
            satisfied = delta < 0 if expected["direction"] == "down" else delta > 0
            if not satisfied:
                raise PromotionError("declared expected effect is not directionally satisfied")
        stable = self.channel_digest(subject, "stable")
        assert stable is not None
        move = self.store.append(
            "channel_move",
            actor,
            {
                "subject": subject,
                "channel": "stable",
                "from_digest": stable,
                "to_digest": active["to_digest"],
                "reason": "promotion",
                "authority": authority,
                "policy_digest": self.policy.digest if authority == "policy" else None,
                "canary": None,
            },
        )
        self.store.append(
            "channel_move",
            actor,
            {
                "subject": subject,
                "channel": "canary",
                "from_digest": active["to_digest"],
                "to_digest": active["to_digest"],
                "reason": "promotion",
                "authority": authority,
                "policy_digest": self.policy.digest if authority == "policy" else None,
                "canary": None,
            },
        )
        return move

    def _expected_effect(self, version_digest: str) -> dict[str, Any] | None:
        version = next(
            version
            for version in self.store.versions.values()
            if version["content_digest"] == version_digest
        )
        proposal_id = version["provenance"].get("proposal_id")
        if proposal_id is None:
            return None
        proposal = self.store.by_id.get(proposal_id)
        if proposal is None:
            return None
        return proposal.get("expected_effect")

    def rollback(
        self,
        subject: str,
        *,
        actor: str,
        to_digest: str | None = None,
    ) -> dict[str, Any]:
        current = self.channel_move(subject, "stable")
        if current is None:
            raise ResolutionError("stable channel is not configured")
        target = to_digest or current["from_digest"]
        if target is None:
            raise ResolutionError("stable channel has no prior digest")
        self._require_subject_version(subject, target)
        return self.store.append(
            "channel_move",
            actor,
            {
                "subject": subject,
                "channel": "stable",
                "from_digest": current["to_digest"],
                "to_digest": target,
                "reason": "rollback",
                "authority": "human",
                "policy_digest": None,
                "canary": None,
            },
        )

    def effect(self, subject: str, version_digest: str) -> dict[str, Any]:
        self._require_subject_version(subject, version_digest)
        observations = [
            record
            for record in self.store.find("observation", subject=subject)
            if record["channel"] == "canary"
            and (record["assignment"] == "control" or record["content_digest"] == version_digest)
        ]
        arms: dict[str, dict[str, list[float]]] = {
            "control": defaultdict(list),
            "canary": defaultdict(list),
        }
        for observation in observations:
            for metric, value in observation["metrics"].items():
                arms[observation["assignment"]][metric].append(float(value))
        metrics: dict[str, Any] = {}
        for metric in sorted(set(arms["control"]) | set(arms["canary"])):
            control = arms["control"].get(metric, [])
            canary = arms["canary"].get(metric, [])
            control_mean = statistics.fmean(control) if control else None
            canary_mean = statistics.fmean(canary) if canary else None
            delta = (
                canary_mean - control_mean
                if canary_mean is not None and control_mean is not None
                else None
            )
            metrics[metric] = {
                "control": {"n": len(control), "mean": control_mean},
                "canary": {"n": len(canary), "mean": canary_mean},
                "delta": delta,
                "interval_95": _difference_interval(control, canary),
            }
        randomized = bool(arms["control"]) and bool(arms["canary"])
        return {
            "subject": subject,
            "version_digest": version_digest,
            "comparison": "randomized" if randomized else "observational",
            "metrics": metrics,
        }

    def _version(self, subject: str, digest: str) -> dict[str, Any]:
        matches = [
            version
            for version in self.store.history(subject)
            if version["content_digest"] == digest
        ]
        if not matches:
            raise IntegrityError(f"unknown version for {subject}: {digest}")
        return matches[-1]

    def _require_subject_version(self, subject: str, digest: str) -> None:
        self._version(subject, digest)


def _assignment_token(salt: str, subject: str, run_id: str) -> str:
    hasher = hashlib.sha256()
    for value in (salt, subject, run_id):
        encoded = value.encode()
        hasher.update(len(encoded).to_bytes(8, "big"))
        hasher.update(encoded)
    return hasher.hexdigest()


def _difference_interval(control: list[float], canary: list[float]) -> list[float] | None:
    if len(control) < 2 or len(canary) < 2:
        return None
    delta = statistics.fmean(canary) - statistics.fmean(control)
    standard_error = math.sqrt(
        statistics.variance(control) / len(control) + statistics.variance(canary) / len(canary)
    )
    return [delta - 1.96 * standard_error, delta + 1.96 * standard_error]
