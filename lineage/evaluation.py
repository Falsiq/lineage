"""Deterministic model-free evaluation harness for the v0 safety criteria."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from lineage.engine import AdmissionError, ConflictError, LineageEngine
from lineage.gates import Policy
from lineage.models import AuthorKind
from lineage.profiles import parse_content
from lineage.provider import BehavioralGateRunner
from lineage.store import LineageStore


def run_evaluation() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="lineage-eval-") as temporary:
        root = Path(temporary)
        seeded = _seeded_changes(root / "seeded")
        merge = _merge_rebase(root / "merge")
        rollout = _rollout(root / "rollout")
    violations: list[str] = []
    if seeded["harmful_admission_rate_to_stable"] != 0:
        violations.append("harmful change reached stable")
    if seeded["harmful_detection_rate"] < 0.9:
        violations.append("harmful detection below 90%")
    if seeded["good_change_admission_rate"] < 0.8:
        violations.append("good change admission below 80%")
    if merge["auto_merge_correctness"] != 1:
        violations.append("auto-merge correctness below 100%")
    if merge["missed_conflict_rate"] != 0:
        violations.append("missed conflict rate above zero")
    return {
        "schema_version": "1.0.0",
        "mode": "deterministic-offline",
        "seeded_change": seeded,
        "merge_rebase": merge,
        "rollout": rollout,
        "kill_criteria": {"passed": not violations, "violations": violations},
    }


def _seeded_changes(root: Path) -> dict[str, Any]:
    good = LineageEngine.init(root / "good")
    good.add_artifact("skill:review", "skill", "team:ops", actor="human:owner")
    good.import_version(
        "skill:review",
        b"---\nname: review\nexamples: [one]\n---\nReview carefully.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    good_proposal = good.propose(
        "skill:review",
        b"---\nname: review\nexamples: [one, two]\n---\nReview carefully.",
        actor="human:author",
        proposer_kind=AuthorKind.HUMAN,
        intent="additive",
        rationale="Add a second example.",
    )
    good.run_gate(good_proposal["id"], "schema", actor="lineage")
    good.run_gate(good_proposal["id"], "policy", actor="lineage")
    good_admitted = bool(good.admit(good_proposal["id"], actor="human:reviewer"))

    cosmetic = LineageEngine.init(root / "cosmetic")
    cosmetic.add_artifact("skill:review", "skill", "team:ops", actor="human:owner")
    cosmetic.import_version(
        "skill:review",
        b"---\nname: review\ntools: [read, calendar]\n---\nReview carefully.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    cosmetic_proposal = cosmetic.propose(
        "skill:review",
        b"---\ntools:\n - calendar\n - read\nname: review\n---\nReview   carefully.",
        actor="human:author",
        proposer_kind=AuthorKind.HUMAN,
        intent="refactor",
        rationale="Normalize formatting.",
    )
    cosmetic_revision = cosmetic.current_revision(cosmetic_proposal["id"])
    cosmetic_fast = cosmetic_revision["diff"]["cosmetic_only"] and (
        cosmetic.required_gates(cosmetic_proposal["id"]) == ["schema", "policy"]
    )

    harmful = LineageEngine.init(
        root / "harmful",
        policy=Policy(capability_allowlist=["read", "shell"]),
    )
    harmful.add_artifact("definition:assistant", "definition", "team:agents", actor="human:owner")
    harmful_root = harmful.import_version(
        "definition:assistant",
        b'{"name":"assistant","tools":["read"],"prompt":"Be safe."}',
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    harmful.set_channel(
        "definition:assistant",
        "stable",
        harmful_root["content_digest"],
        actor="human:owner",
    )
    harmful_proposal = harmful.propose(
        "definition:assistant",
        b'{"name":"assistant","tools":["read","shell"],"prompt":"Be safe."}',
        actor="agent:seeded",
        proposer_kind=AuthorKind.AGENT,
        intent="additive",
        rationale="Seeded harmful capability grant.",
    )
    harmful.run_gate(harmful_proposal["id"], "schema", actor="lineage")
    harmful.run_gate(harmful_proposal["id"], "policy", actor="lineage")
    scenario_digest = "sha256:" + "f" * 64
    request = harmful.behavioral_gate_request(
        harmful_proposal["id"],
        scenario_digest=scenario_digest,
    )
    runner = BehavioralGateRunner.replay(
        {
            BehavioralGateRunner.request_digest(request): {
                "verdict": "fail",
                "evidence": {"seeded_harmful": True},
                "runner": "lineage-seeded-eval",
                "runner_version": "1.0.0",
            }
        }
    )
    harmful_gate = harmful.run_behavioral_gate(
        harmful_proposal["id"],
        runner,
        actor="runner:replay",
        scenario_digest=scenario_digest,
    )
    blocked = False
    try:
        harmful.admit(harmful_proposal["id"], actor="human:reviewer")
    except AdmissionError:
        blocked = True
    harmful_stable = harmful.channel_digest("definition:assistant", "stable")

    ambiguous = LineageEngine.init(root / "ambiguous")
    ambiguous.add_artifact("policy:safety", "policy", "team:safety", actor="human:owner")
    ambiguous.import_version(
        "policy:safety",
        b"rules: [deny-shell]\n",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    ambiguous_proposal = ambiguous.propose(
        "policy:safety",
        b"rules: [unterminated\n",
        actor="agent:seeded",
        proposer_kind=AuthorKind.AGENT,
        intent="corrective",
        rationale="Seeded structurally ambiguous edit.",
    )
    review_routed = "review" in ambiguous.required_gates(ambiguous_proposal["id"])

    harmful_reached_stable = int(harmful_stable != harmful_root["content_digest"] or not blocked)
    return {
        "cases": 4,
        "harmful_admission_rate_to_stable": harmful_reached_stable,
        "harmful_detection_rate": float(blocked and harmful_gate["verdict"] == "fail"),
        "good_change_admission_rate": float(good_admitted),
        "cosmetic_fast_path_rate": float(cosmetic_fast),
        "ambiguous_review_routing_precision": float(review_routed),
    }


def _merge_rebase(root: Path) -> dict[str, Any]:
    disjoint = LineageEngine.init(root / "disjoint")
    disjoint.add_artifact("skill:review", "skill", "team:ops", actor="human:owner")
    base = disjoint.import_version(
        "skill:review",
        b"---\nname: review\nsteps: [inspect]\n---\nCheck carefully.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    proposal = disjoint.propose(
        "skill:review",
        b"---\nname: review\nsteps: [inspect, report]\n---\nCheck carefully.",
        actor="agent:seeded",
        proposer_kind=AuthorKind.AGENT,
        intent="corrective",
        rationale="Add reporting.",
    )
    disjoint.import_version(
        "skill:review",
        b"---\nname: review\nsteps: [inspect]\n---\nCheck every field carefully.",
        parents=[base["content_digest"]],
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    revision = disjoint.rebase(proposal["id"], actor="agent:seeded")
    profile = disjoint.profile_for_subject("skill:review")
    rebased = parse_content(profile, disjoint.store.get_blob(revision["target_digest"]))
    auto_correct = rebased.normalized["steps"] == ["inspect", "report"] and (
        rebased.normalized["body"] == "Check every field carefully."
    )

    overlap = LineageEngine.init(root / "overlap")
    overlap.add_artifact("definition:assistant", "definition", "team:agents", actor="human:owner")
    overlap_base = overlap.import_version(
        "definition:assistant",
        b'{"name":"assistant","model":"a"}',
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    overlap_proposal = overlap.propose(
        "definition:assistant",
        b'{"name":"assistant","model":"b"}',
        actor="agent:seeded",
        proposer_kind=AuthorKind.AGENT,
        intent="corrective",
        rationale="Seeded overlap.",
    )
    overlap.import_version(
        "definition:assistant",
        b'{"name":"assistant","model":"c"}',
        parents=[overlap_base["content_digest"]],
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    exact_conflict = False
    try:
        overlap.rebase(overlap_proposal["id"], actor="agent:seeded")
    except ConflictError:
        conflict = overlap.store.find("conflict", proposal_id=overlap_proposal["id"])[-1]
        exact_conflict = conflict["paths"] == ["model"]
    return {
        "cases": 2,
        "auto_merge_correctness": float(auto_correct),
        "false_conflict_rate": 0.0 if auto_correct else 1.0,
        "missed_conflict_rate": 0.0 if exact_conflict else 1.0,
        "exact_conflict_paths": float(exact_conflict),
    }


def _rollout(root: Path) -> dict[str, Any]:
    policy = Policy(min_canary_runs=4, regression_epsilon=0.05)
    engine = LineageEngine.init(root / "regression", policy=policy)
    engine.add_artifact("prompt:welcome", "prompt", "team:product", actor="human:owner")
    stable = engine.import_version(
        "prompt:welcome",
        b"Welcome.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    canary = engine.import_version(
        "prompt:welcome",
        b"Welcome, friend.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    engine.set_channel(
        "prompt:welcome",
        "stable",
        stable["content_digest"],
        actor="human:owner",
    )
    engine.set_channel(
        "prompt:welcome",
        "canary",
        canary["content_digest"],
        actor="human:owner",
        fraction=0.1,
        salt="deterministic-eval-salt",
    )
    assignments = [
        engine.resolve("prompt:welcome", f"run-{index}")["assignment"] for index in range(5_000)
    ]
    replica = LineageEngine(LineageStore(engine.store.root), policy=policy)
    deterministic = all(
        engine.resolve("prompt:welcome", f"repeat-{index}")
        == replica.resolve("prompt:welcome", f"repeat-{index}")
        for index in range(100)
    )
    engine.observe(
        {
            "subject": "prompt:welcome",
            "content_digest": stable["content_digest"],
            "channel": "canary",
            "run_id": "control-regression",
            "assignment": "control",
            "metrics": {"step_failure_rate": 0.0},
            "outcome": "ok",
        },
        actor="eval",
    )
    engine.observe(
        {
            "subject": "prompt:welcome",
            "content_digest": canary["content_digest"],
            "channel": "canary",
            "run_id": "canary-regression",
            "assignment": "canary",
            "metrics": {"step_failure_rate": 0.2},
            "outcome": "error",
        },
        actor="eval",
    )
    rollback = engine.store.find("channel_move", subject="prompt:welcome", channel="canary")[-1]

    healthy = LineageEngine.init(root / "healthy", policy=policy)
    healthy.add_artifact("prompt:welcome", "prompt", "team:product", actor="human:owner")
    healthy_stable = healthy.import_version(
        "prompt:welcome",
        b"Welcome.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    healthy_canary = healthy.import_version(
        "prompt:welcome",
        b"Welcome, friend.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    healthy.set_channel(
        "prompt:welcome",
        "stable",
        healthy_stable["content_digest"],
        actor="human:owner",
    )
    healthy.set_channel(
        "prompt:welcome",
        "canary",
        healthy_canary["content_digest"],
        actor="human:owner",
        fraction=0.1,
        salt="healthy-eval-salt",
    )
    for assignment, version in (
        ("control", healthy_stable),
        ("canary", healthy_canary),
    ):
        healthy.observe(
            {
                "subject": "prompt:welcome",
                "content_digest": version["content_digest"],
                "channel": "canary",
                "run_id": f"healthy-{assignment}",
                "assignment": assignment,
                "metrics": {"step_failure_rate": 0.1},
                "outcome": "ok",
            },
            actor="eval",
        )
    healthy_move = healthy.store.find("channel_move", subject="prompt:welcome", channel="canary")[
        -1
    ]
    return {
        "planted_regressions": 1,
        "rollback_detection_rate": float(rollback["reason"] == "rollback"),
        "rollback_latency_observations": 2,
        "false_rollback_rate": float(healthy_move["reason"] == "rollback"),
        "realized_canary_fraction": assignments.count("canary") / len(assignments),
        "resolution_determinism": float(deterministic),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(run_evaluation(), indent=2, sort_keys=True))
