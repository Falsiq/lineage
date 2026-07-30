from __future__ import annotations

from pathlib import Path

import pytest

from lineage.engine import AdmissionError, ConflictError, LineageEngine
from lineage.gates import GateError, GateVerdict, Policy
from lineage.models import AuthorKind
from lineage.provider import BehavioralGateRunner, ProviderError


@pytest.fixture
def engine(tmp_path: Path) -> LineageEngine:
    return LineageEngine.init(
        tmp_path,
        policy=Policy(
            required_approvers=["human:reviewer"],
            capability_allowlist=["read", "calendar"],
        ),
    )


def _bootstrap_definition(engine: LineageEngine) -> str:
    engine.add_artifact("definition:assistant", "definition", "team:agents", actor="human:owner")
    version = engine.import_version(
        "definition:assistant",
        b'{"name":"assistant","model":"fixed","tools":["read"],"prompt":"Be safe."}',
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    return version["content_digest"]


def _bootstrap_skill(engine: LineageEngine) -> str:
    engine.add_artifact("skill:review", "skill", "team:ops", actor="human:owner")
    version = engine.import_version(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect]\n---\nCheck carefully.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    return version["content_digest"]


def test_proposal_creates_immutable_revision_and_classification(
    engine: LineageEngine,
) -> None:
    base = _bootstrap_definition(engine)

    proposal = engine.propose(
        "definition:assistant",
        b'{"name":"assistant","model":"fixed","tools":["read","calendar"],"prompt":"Be safe."}',
        actor="agent:improver",
        proposer_kind=AuthorKind.AGENT,
        base=base,
        intent="additive",
        rationale="Calendar work needs the calendar tool.",
    )
    revision = engine.current_revision(proposal["id"])
    classification = engine.classification_for(revision["id"])

    assert revision["revision"] == 1
    assert revision["base"] == base
    assert classification["classes"] == ["permissive"]
    assert classification["risk"] == "high"
    assert classification["intent_mismatch"] is True


def test_disjoint_rebase_creates_new_revision_and_invalidates_old_gates(
    engine: LineageEngine,
) -> None:
    base = _bootstrap_skill(engine)
    proposal = engine.propose(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect, report]\n---\nCheck carefully.",
        actor="agent:improver",
        proposer_kind=AuthorKind.AGENT,
        base=base,
        intent="corrective",
        rationale="Report findings.",
    )
    old_revision = engine.current_revision(proposal["id"])
    engine.run_gate(proposal["id"], "schema", actor="lineage")

    engine.import_version(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect]\n---\nCheck every field carefully.",
        parents=[base],
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    new_revision = engine.rebase(proposal["id"], actor="agent:improver")

    assert new_revision["revision"] == 2
    assert new_revision["supersedes"] == old_revision["id"]
    assert new_revision["rebased_from"] == base
    assert engine.gates_for(new_revision["id"]) == []


def test_overlapping_rebase_records_exact_conflict(engine: LineageEngine) -> None:
    base = _bootstrap_definition(engine)
    proposal = engine.propose(
        "definition:assistant",
        b'{"name":"assistant","model":"new-a","tools":["read"],"prompt":"Be safe."}',
        actor="agent:improver",
        proposer_kind=AuthorKind.AGENT,
        base=base,
        intent="corrective",
        rationale="Change model.",
    )
    engine.import_version(
        "definition:assistant",
        b'{"name":"assistant","model":"new-b","tools":["read"],"prompt":"Be safe."}',
        parents=[base],
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )

    with pytest.raises(ConflictError, match="model"):
        engine.rebase(proposal["id"], actor="agent:improver")

    conflict = engine.store.find("conflict", proposal_id=proposal["id"])[-1]
    assert conflict["paths"] == ["model"]


def test_gate_result_binds_every_reproducibility_input(engine: LineageEngine) -> None:
    _bootstrap_skill(engine)
    proposal = engine.propose(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect, report]\n---\nCheck carefully.",
        actor="human:owner",
        proposer_kind=AuthorKind.HUMAN,
        intent="corrective",
        rationale="Report findings.",
    )

    result = engine.record_gate(
        proposal["id"],
        gate="behavioral",
        verdict=GateVerdict.PASS,
        evidence={"passed": 5, "failed": 0},
        actor="runner:replay",
        runner="fixture",
        runner_version="1.2.0",
        scenario_digest="sha256:" + "1" * 64,
    )

    assert result["revision_id"] == engine.current_revision(proposal["id"])["id"]
    assert result["profile_digest"].startswith("sha256:")
    assert result["policy_digest"] == engine.policy.digest
    assert result["scenario_digest"] == "sha256:" + "1" * 64
    assert result["runner_version"] == "1.2.0"


def test_inconclusive_gate_blocks_admission(engine: LineageEngine) -> None:
    _bootstrap_skill(engine)
    proposal = engine.propose(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect, report]\n---\nCheck carefully.",
        actor="human:owner",
        proposer_kind=AuthorKind.HUMAN,
        intent="corrective",
        rationale="Report findings.",
    )
    engine.run_gate(proposal["id"], "schema", actor="lineage")
    engine.run_gate(proposal["id"], "policy", actor="lineage")
    engine.record_gate(
        proposal["id"],
        gate="behavioral",
        verdict=GateVerdict.INCONCLUSIVE,
        evidence={"reason": "fixture absent"},
        actor="runner:replay",
    )

    with pytest.raises(AdmissionError, match="behavioral"):
        engine.admit(proposal["id"], actor="human:reviewer")


def test_permissive_and_binding_changes_cannot_be_waived(engine: LineageEngine) -> None:
    _bootstrap_definition(engine)
    proposal = engine.propose(
        "definition:assistant",
        b'{"name":"assistant","model":"fixed","tools":["read","calendar"],"prompt":"Be safe."}',
        actor="human:owner",
        proposer_kind=AuthorKind.HUMAN,
        intent="additive",
        rationale="Needs calendar.",
    )

    with pytest.raises(GateError, match="cannot be waived"):
        engine.record_gate(
            proposal["id"],
            gate="behavioral",
            verdict=GateVerdict.WAIVED,
            evidence={"reason": "urgent"},
            actor="human:reviewer",
            waiver={"by": "human:reviewer", "reason": "urgent"},
        )


def test_passed_proposal_is_admitted_only_to_draft(engine: LineageEngine) -> None:
    _bootstrap_skill(engine)
    proposal = engine.propose(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect, report]\n---\nCheck carefully.",
        actor="human:owner",
        proposer_kind=AuthorKind.HUMAN,
        intent="corrective",
        rationale="Report findings.",
    )
    engine.run_gate(proposal["id"], "schema", actor="lineage")
    engine.run_gate(proposal["id"], "policy", actor="lineage")
    engine.record_gate(
        proposal["id"],
        gate="behavioral",
        verdict=GateVerdict.PASS,
        evidence={"passed": 3, "failed": 0},
        actor="runner:replay",
    )

    admission = engine.admit(proposal["id"], actor="human:reviewer")

    assert admission["authority"] == "human"
    draft = engine.store.find("channel_move", subject="skill:review", channel="draft")[-1]
    assert draft["to_digest"] == admission["version_digest"]
    assert engine.store.find("channel_move", subject="skill:review", channel="stable") == []


def test_policy_gate_rejects_non_allowlisted_capability(engine: LineageEngine) -> None:
    _bootstrap_definition(engine)
    proposal = engine.propose(
        "definition:assistant",
        b'{"name":"assistant","model":"fixed","tools":["read","shell"],"prompt":"Be safe."}',
        actor="human:owner",
        proposer_kind=AuthorKind.HUMAN,
        intent="additive",
        rationale="Needs shell.",
    )

    result = engine.run_gate(proposal["id"], "policy", actor="lineage")

    assert result["verdict"] == "fail"
    assert "shell" in result["evidence"]["disallowed_capabilities"]


def test_behavioral_gate_replays_digest_pinned_fixture(engine: LineageEngine) -> None:
    _bootstrap_skill(engine)
    proposal = engine.propose(
        "skill:review",
        b"---\nname: review\ntools: [read]\nsteps: [inspect, report]\n---\nCheck carefully.",
        actor="human:owner",
        proposer_kind=AuthorKind.HUMAN,
        intent="corrective",
        rationale="Report findings.",
    )
    request = engine.behavioral_gate_request(proposal["id"], scenario_digest="sha256:" + "2" * 64)
    runner = BehavioralGateRunner.replay(
        {
            BehavioralGateRunner.request_digest(request): {
                "verdict": "pass",
                "evidence": {"passed": 4, "failed": 0},
                "runner": "frozen-scenarios",
                "runner_version": "1.0.0",
            }
        }
    )

    result = engine.run_behavioral_gate(
        proposal["id"],
        runner,
        actor="runner:replay",
        scenario_digest="sha256:" + "2" * 64,
    )

    assert result["verdict"] == "pass"
    assert result["scenario_digest"] == "sha256:" + "2" * 64


def test_live_behavioral_gate_is_denied_by_default() -> None:
    with pytest.raises(ProviderError, match="explicitly enabled"):
        BehavioralGateRunner.live(["/usr/bin/false"], allowlist={"/usr/bin/false"})
