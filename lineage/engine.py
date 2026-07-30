"""High-level mutation, admission, and revision workflows."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal

import yaml

from lineage.canonical import canonical_json, digest_json, require_digest
from lineage.classification import classify_diff
from lineage.diffing import typed_diff
from lineage.gates import GateError, GateVerdict, Policy, required_gates, validate_waiver
from lineage.models import AuthorKind, Evidence, ExpectedEffect
from lineage.profiles import ParsedContent, Profile, ProfileRegistry, load_profile, parse_content
from lineage.provider import BehavioralGateRunner
from lineage.rollout import RolloutController
from lineage.store import IntegrityError, LineageStore

Intent = Literal["corrective", "additive", "restrictive", "refactor", "unknown"]


class ConflictError(RuntimeError):
    """Raised when a proposal and current head touch overlapping structural paths."""


class AdmissionError(RuntimeError):
    """Raised when a proposal has not met every admission invariant."""


class LineageEngine:
    def __init__(
        self,
        store: LineageStore,
        *,
        profiles: ProfileRegistry | None = None,
        policy: Policy | None = None,
    ) -> None:
        self.store = store
        self.profiles = profiles or ProfileRegistry.builtins()
        self.policy = policy or Policy()
        for record in store.find("profile"):
            profile = load_profile(store.get_blob(record["body_digest"]))
            if profile.name not in self.profiles.names():
                self.profiles.add(profile)
        self.rollout = RolloutController(store, self.policy)

    @classmethod
    def init(
        cls,
        root: Path | str,
        *,
        profiles: ProfileRegistry | None = None,
        policy: Policy | None = None,
    ) -> LineageEngine:
        return cls(LineageStore.init(root), profiles=profiles, policy=policy)

    def add_artifact(self, subject: str, profile: str, owner: str, *, actor: str) -> dict[str, Any]:
        self.profiles[profile]
        return self.store.add_artifact(subject, profile, owner, actor=actor)

    def add_profile(self, body: bytes, *, actor: str) -> dict[str, Any]:
        profile = load_profile(body)
        if profile.name in self.profiles.names():
            raise ValueError(f"profile already exists: {profile.name}")
        body_digest = self.store.put_blob(body)
        record = self.store.append(
            "profile",
            actor,
            {
                "name": profile.name,
                "profile_digest": profile.digest,
                "body_digest": body_digest,
            },
        )
        self.profiles.add(profile)
        return record

    def import_version(
        self,
        subject: str,
        body: bytes,
        *,
        actor: str,
        author_kind: AuthorKind,
        parents: list[str] | None = None,
    ) -> dict[str, Any]:
        profile = self.profile_for_subject(subject)
        parsed = parse_content(profile, body)
        selected_parents = parents
        if selected_parents is None:
            head = self.head(subject)
            selected_parents = [] if head is None else [head["content_digest"]]
        return self.store.add_version(
            subject,
            body,
            parents=selected_parents,
            authored_by=actor,
            author_kind=author_kind,
            structural_digest=parsed.structural_digest,
        )

    def profile_for_subject(self, subject: str) -> Profile:
        try:
            artifact = self.store.artifacts[subject]
        except KeyError as error:
            raise IntegrityError(f"unknown artifact: {subject}") from error
        return self.profiles[artifact["profile"]]

    def head(self, subject: str) -> dict[str, Any] | None:
        history = self.store.history(subject)
        return history[-1] if history else None

    def propose(
        self,
        subject: str,
        body: bytes,
        *,
        actor: str,
        proposer_kind: AuthorKind,
        intent: Intent,
        rationale: str,
        base: str | None = None,
        evidence: dict[str, Any] | None = None,
        expected_effect: dict[str, Any] | None = None,
        proposer_version: str | None = None,
    ) -> dict[str, Any]:
        if not rationale.strip():
            raise ValueError("proposal rationale must not be empty")
        if len(body) > self.policy.max_content_bytes:
            raise ValueError("proposed content exceeds policy size cap")
        head = self.head(subject)
        if head is None:
            raise IntegrityError("cannot propose before a root version exists")
        selected_base = base or head["content_digest"]
        if selected_base not in self.store.versions:
            raise IntegrityError(f"unknown proposal base: {selected_base}")
        if self.store.versions[selected_base]["subject"] != subject:
            raise IntegrityError("proposal base belongs to another subject")
        validated_evidence = Evidence.model_validate(evidence or {}).model_dump(mode="json")
        validated_effect = (
            ExpectedEffect.model_validate(expected_effect).model_dump(mode="json")
            if expected_effect is not None
            else None
        )
        profile = self.profile_for_subject(subject)
        base_parsed = self._parse_digest(profile, selected_base)
        target_parsed = parse_content(profile, body)
        change = typed_diff(base_parsed, target_parsed, profile)
        classification = classify_diff(change, profile)
        target_digest = self.store.put_blob(body)
        proposal = self.store.append(
            "proposal",
            actor,
            {
                "subject": subject,
                "intent": intent,
                "rationale": rationale,
                "evidence": validated_evidence,
                "expected_effect": validated_effect,
                "proposed_by": actor,
                "proposer_kind": proposer_kind.value,
                "proposer_version": proposer_version,
            },
        )
        self._append_revision(
            proposal,
            revision=1,
            base=selected_base,
            target_digest=target_digest,
            change=change,
            classification=classification.as_dict(),
            actor=actor,
            supersedes=None,
            rebased_from=None,
        )
        return proposal

    def _append_revision(
        self,
        proposal: dict[str, Any],
        *,
        revision: int,
        base: str,
        target_digest: str,
        change: dict[str, Any],
        classification: dict[str, Any],
        actor: str,
        supersedes: str | None,
        rebased_from: str | None,
    ) -> dict[str, Any]:
        revision_record = self.store.append(
            "proposal_revision",
            actor,
            {
                "proposal_id": proposal["id"],
                "revision": revision,
                "base": base,
                "target_digest": target_digest,
                "diff": change,
                "supersedes": supersedes,
                "rebased_from": rebased_from,
            },
        )
        classes = set(classification["classes"])
        mismatch = proposal["intent"] not in classes
        self.store.append(
            "classification",
            "lineage",
            {
                "proposal_id": proposal["id"],
                "revision_id": revision_record["id"],
                **classification,
                "intent_mismatch": mismatch,
            },
        )
        return revision_record

    def current_revision(self, proposal_id: str) -> dict[str, Any]:
        revisions = self.store.find("proposal_revision", proposal_id=proposal_id)
        if not revisions:
            raise IntegrityError(f"unknown proposal: {proposal_id}")
        return revisions[-1]

    def classification_for(self, revision_id: str) -> dict[str, Any]:
        matches = self.store.find("classification", revision_id=revision_id)
        if not matches:
            raise IntegrityError(f"missing classification for revision: {revision_id}")
        return matches[-1]

    def proposal(self, proposal_id: str) -> dict[str, Any]:
        record = self.store.by_id.get(proposal_id)
        if record is None or record["kind"] != "proposal":
            raise IntegrityError(f"unknown proposal: {proposal_id}")
        return record

    def rebase(self, proposal_id: str, *, actor: str) -> dict[str, Any]:
        proposal = self.proposal(proposal_id)
        revision = self.current_revision(proposal_id)
        head = self.head(proposal["subject"])
        assert head is not None
        if revision["base"] == head["content_digest"]:
            return revision
        profile = self.profile_for_subject(proposal["subject"])
        base_parsed = self._parse_digest(profile, revision["base"])
        target_parsed = self._parse_digest(profile, revision["target_digest"])
        head_parsed = self._parse_digest(profile, head["content_digest"])
        proposal_change = typed_diff(base_parsed, target_parsed, profile)
        intervening_change = typed_diff(base_parsed, head_parsed, profile)
        overlap = sorted(set(proposal_change["paths"]) & set(intervening_change["paths"]))
        if overlap:
            self.store.append(
                "conflict",
                actor,
                {
                    "proposal_id": proposal_id,
                    "revision_id": revision["id"],
                    "against": head["content_digest"],
                    "conflict_kind": "field",
                    "paths": overlap,
                    "detail": "proposal and current head modify the same structural fields",
                },
            )
            raise ConflictError(f"proposal conflicts at: {', '.join(overlap)}")
        combined = deepcopy(head_parsed.normalized)
        for path in proposal_change["paths"]:
            if path in target_parsed.normalized:
                combined[path] = target_parsed.normalized[path]
            else:
                combined.pop(path, None)
        rebased_body = render_content(profile, combined)
        rebased_parsed = parse_content(profile, rebased_body)
        rebased_change = typed_diff(head_parsed, rebased_parsed, profile)
        classification = classify_diff(rebased_change, profile).as_dict()
        target_digest = self.store.put_blob(rebased_body)
        return self._append_revision(
            proposal,
            revision=revision["revision"] + 1,
            base=head["content_digest"],
            target_digest=target_digest,
            change=rebased_change,
            classification=classification,
            actor=actor,
            supersedes=revision["id"],
            rebased_from=revision["base"],
        )

    def required_gates(self, proposal_id: str) -> list[str]:
        revision = self.current_revision(proposal_id)
        classification = self.classification_for(revision["id"])
        profile = self.profile_for_subject(self.proposal(proposal_id)["subject"])
        return required_gates(classification, revision["diff"], profile)

    def run_gate(self, proposal_id: str, gate: str, *, actor: str) -> dict[str, Any]:
        revision = self.current_revision(proposal_id)
        proposal = self.proposal(proposal_id)
        profile = self.profile_for_subject(proposal["subject"])
        target = self._parse_digest(profile, revision["target_digest"])
        if gate == "schema":
            verdict = GateVerdict.PASS
            evidence = {
                "degraded": target.degraded,
                "structural_digest": target.structural_digest,
            }
        elif gate == "policy":
            changed_paths = set(revision["diff"]["paths"])
            forbidden = sorted(changed_paths & set(self.policy.forbidden_paths))
            target_tools = set(target.normalized.get("tools", []))
            disallowed = (
                sorted(target_tools - set(self.policy.capability_allowlist))
                if self.policy.capability_allowlist
                else []
            )
            verdict = GateVerdict.FAIL if forbidden or disallowed else GateVerdict.PASS
            evidence = {
                "forbidden_paths": forbidden,
                "disallowed_capabilities": disallowed,
            }
        elif gate == "review":
            approved = not self.policy.required_approvers or actor in self.policy.required_approvers
            verdict = GateVerdict.PASS if approved else GateVerdict.FAIL
            evidence = {"reviewer": actor, "approved": approved}
        elif gate == "behavioral":
            raise GateError("behavioral gate requires a replay or allowlisted external runner")
        else:
            raise GateError(f"unknown gate: {gate}")
        return self.record_gate(
            proposal_id,
            gate=gate,
            verdict=verdict,
            evidence=evidence,
            actor=actor,
            runner="lineage",
            runner_version="0.1.0",
        )

    def behavioral_gate_request(
        self,
        proposal_id: str,
        *,
        scenario_digest: str,
    ) -> dict[str, Any]:
        require_digest(scenario_digest)
        proposal = self.proposal(proposal_id)
        revision = self.current_revision(proposal_id)
        head = self.head(proposal["subject"])
        assert head is not None
        return {
            "contract_version": "1.0.0",
            "request_id": revision["id"],
            "op": "gate.run",
            "payload": {
                "proposal_id": proposal_id,
                "revision_id": revision["id"],
                "subject": proposal["subject"],
                "base_digest": revision["base"],
                "target_digest": revision["target_digest"],
                "control_digest": head["content_digest"],
                "profile_digest": revision["diff"]["profile_digest"],
                "policy_digest": self.policy.digest,
                "scenario_digest": scenario_digest,
            },
        }

    def run_behavioral_gate(
        self,
        proposal_id: str,
        runner: BehavioralGateRunner,
        *,
        actor: str,
        scenario_digest: str,
    ) -> dict[str, Any]:
        request = self.behavioral_gate_request(
            proposal_id,
            scenario_digest=scenario_digest,
        )
        response = runner.run(request)
        return self.record_gate(
            proposal_id,
            gate="behavioral",
            verdict=response.verdict,
            evidence=response.evidence,
            actor=actor,
            runner=response.runner,
            runner_version=response.runner_version,
            scenario_digest=scenario_digest,
        )

    def record_gate(
        self,
        proposal_id: str,
        *,
        gate: str,
        verdict: GateVerdict,
        evidence: dict[str, Any],
        actor: str,
        runner: str | None = None,
        runner_version: str | None = None,
        scenario_digest: str | None = None,
        waiver: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if gate not in {"schema", "policy", "behavioral", "review"}:
            raise GateError(f"unknown gate: {gate}")
        revision = self.current_revision(proposal_id)
        classification = self.classification_for(revision["id"])
        if verdict is GateVerdict.WAIVED:
            validate_waiver(classification, waiver)
        profile = self.profile_for_subject(self.proposal(proposal_id)["subject"])
        selected_scenario = scenario_digest or digest_json({"scenario_set": None})
        require_digest(selected_scenario)
        evidence_digest = self.store.put_blob(canonical_json(evidence))
        return self.store.append(
            "gate_result",
            actor,
            {
                "proposal_id": proposal_id,
                "revision_id": revision["id"],
                "gate": gate,
                "verdict": verdict.value,
                "evidence_digest": evidence_digest,
                "evidence": evidence,
                "runner": runner,
                "runner_version": runner_version,
                "profile_digest": profile.digest,
                "policy_digest": self.policy.digest,
                "scenario_digest": selected_scenario,
                "waiver": waiver,
            },
        )

    def gates_for(self, revision_id: str) -> list[dict[str, Any]]:
        return self.store.find("gate_result", revision_id=revision_id)

    def admit(
        self,
        proposal_id: str,
        *,
        actor: str,
        authority: Literal["human", "policy"] = "human",
    ) -> dict[str, Any]:
        proposal = self.proposal(proposal_id)
        revision = self.current_revision(proposal_id)
        head = self.head(proposal["subject"])
        assert head is not None
        if revision["base"] != head["content_digest"]:
            raise AdmissionError("proposal is stale and must be rebased")
        classification = self.classification_for(revision["id"])
        classes = set(classification["classes"])
        if authority == "policy":
            if not self.policy.allow_policy_admission:
                raise AdmissionError("policy admission is not enabled")
            if classes & {"permissive", "binding_change"}:
                raise AdmissionError("policy cannot admit permissive or binding changes")
        latest_by_gate = {result["gate"]: result for result in self.gates_for(revision["id"])}
        gate_ids: list[str] = []
        for gate in self.required_gates(proposal_id):
            result = latest_by_gate.get(gate)
            if result is None or result["verdict"] not in {"pass", "waived"}:
                raise AdmissionError(f"required gate has not passed: {gate}")
            gate_ids.append(result["id"])
        profile = self.profile_for_subject(proposal["subject"])
        target = self.store.get_blob(revision["target_digest"])
        parsed = parse_content(profile, target)
        version = self.store.add_version(
            proposal["subject"],
            target,
            parents=[head["content_digest"]],
            authored_by=actor,
            author_kind=AuthorKind.HUMAN if authority == "human" else AuthorKind.AGENT,
            structural_digest=parsed.structural_digest,
            proposal_id=proposal_id,
        )
        admission = self.store.append(
            "admission",
            actor,
            {
                "proposal_id": proposal_id,
                "revision_id": revision["id"],
                "version_digest": version["content_digest"],
                "rebased_from": revision["rebased_from"],
                "gates": gate_ids,
                "authority": authority,
                "policy_digest": self.policy.digest if authority == "policy" else None,
            },
        )
        previous_draft = self._channel_digest(proposal["subject"], "draft")
        self.store.append(
            "channel_move",
            actor,
            {
                "subject": proposal["subject"],
                "channel": "draft",
                "from_digest": previous_draft,
                "to_digest": version["content_digest"],
                "reason": "initial" if previous_draft is None else "manual",
                "authority": authority,
                "policy_digest": self.policy.digest if authority == "policy" else None,
                "canary": None,
            },
        )
        return admission

    def _channel_digest(self, subject: str, channel: str) -> str | None:
        moves = self.store.find("channel_move", subject=subject, channel=channel)
        return moves[-1]["to_digest"] if moves else None

    def _parse_digest(self, profile: Profile, digest: str) -> ParsedContent:
        return parse_content(profile, self.store.get_blob(digest))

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
    ) -> dict[str, Any]:
        return self.rollout.set_channel(
            subject,
            channel,
            digest,
            actor=actor,
            authority=authority,
            fraction=fraction,
            salt=salt,
        )

    def channel_digest(self, subject: str, channel: str) -> str | None:
        return self.rollout.channel_digest(subject, channel)

    def resolve(
        self,
        subject: str,
        run_id: str,
        *,
        channel: str = "stable",
    ) -> dict[str, Any]:
        return self.rollout.resolve(subject, run_id, channel=channel)

    def observe(self, payload: dict[str, Any], *, actor: str) -> dict[str, Any]:
        return self.rollout.observe(payload, actor=actor)

    def promote(
        self,
        subject: str,
        *,
        actor: str,
        authority: Literal["human", "policy"] = "human",
    ) -> dict[str, Any]:
        return self.rollout.promote(subject, actor=actor, authority=authority)

    def rollback(
        self,
        subject: str,
        *,
        actor: str,
        to_digest: str | None = None,
    ) -> dict[str, Any]:
        return self.rollout.rollback(subject, actor=actor, to_digest=to_digest)

    def effect(self, subject: str, version_digest: str) -> dict[str, Any]:
        return self.rollout.effect(subject, version_digest)

    def attribution(self) -> dict[str, Any]:
        by_proposer: dict[str, dict[str, Any]] = {}
        for proposal in self.store.iter_records({"proposal"}):
            by_proposer[proposal["proposed_by"]] = {
                "proposals": 0,
                "admissions": 0,
                "gate_failures": 0,
                "intent_mismatches": 0,
                "rollbacks": 0,
                "proposer_kind": proposal["proposer_kind"],
                "proposer_version": proposal["proposer_version"],
            }
        for proposal in self.store.iter_records({"proposal"}):
            stats = by_proposer[proposal["proposed_by"]]
            stats["proposals"] += 1
            revisions = self.store.find("proposal_revision", proposal_id=proposal["id"])
            classifications = [self.classification_for(revision["id"]) for revision in revisions]
            stats["intent_mismatches"] += sum(
                bool(classification["intent_mismatch"]) for classification in classifications
            )
            stats["admissions"] += len(self.store.find("admission", proposal_id=proposal["id"]))
            stats["gate_failures"] += sum(
                result["verdict"] == "fail"
                for result in self.store.find("gate_result", proposal_id=proposal["id"])
            )
            admitted_versions = {
                admission["version_digest"]
                for admission in self.store.find("admission", proposal_id=proposal["id"])
            }
            stats["rollbacks"] += sum(
                move["reason"] == "rollback" and move.get("from_digest") in admitted_versions
                for move in self.store.iter_records({"channel_move"})
            )
        by_class: dict[str, dict[str, int]] = {}
        for classification in self.store.iter_records({"classification"}):
            for class_name in classification["classes"]:
                class_stats = by_class.setdefault(
                    class_name, {"classifications": 0, "gate_failures": 0}
                )
                class_stats["classifications"] += 1
                class_stats["gate_failures"] += sum(
                    result["verdict"] == "fail"
                    for result in self.store.find(
                        "gate_result", revision_id=classification["revision_id"]
                    )
                )
        return {"by_proposer": by_proposer, "by_class": by_class}

    def gate_alerts(self, *, minimum_results: int = 10) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        for gate in ("schema", "policy", "behavioral", "review"):
            results = self.store.find("gate_result", gate=gate)
            if len(results) >= minimum_results and all(
                result["verdict"] == "pass" for result in results
            ):
                alerts.append(
                    self.store.append(
                        "gate_alert",
                        "lineage",
                        {
                            "gate": gate,
                            "window": len(results),
                            "pass_rate": 1.0,
                            "reason": "gate has no discriminating failures",
                        },
                    )
                )
        return alerts


def render_content(profile: Profile, normalized: dict[str, Any]) -> bytes:
    if profile.format == "json":
        return canonical_json(normalized)
    if profile.format == "yaml":
        return yaml.safe_dump(
            normalized,
            allow_unicode=True,
            sort_keys=True,
            default_flow_style=False,
        ).encode()
    if profile.format == "text":
        return str(normalized.get("body", "")).encode()
    if profile.format == "markdown+frontmatter":
        metadata = {key: value for key, value in normalized.items() if key != "body"}
        frontmatter = yaml.safe_dump(
            metadata,
            allow_unicode=True,
            sort_keys=True,
            default_flow_style=False,
        ).strip()
        body = str(normalized.get("body", ""))
        return f"---\n{frontmatter}\n---\n{body}\n".encode()
    if profile.format == "toml":
        lines = [
            f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in normalized.items()
        ]
        return ("\n".join(lines) + "\n").encode()
    raise ValueError(f"unsupported profile format: {profile.format}")
