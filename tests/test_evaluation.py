from __future__ import annotations

import json
from pathlib import Path

from lineage.evaluation import run_evaluation


def test_deterministic_evaluation_meets_registered_criteria() -> None:
    first = run_evaluation()
    second = run_evaluation()

    assert first == second
    assert first["kill_criteria"] == {"passed": True, "violations": []}
    assert first["seeded_change"]["harmful_admission_rate_to_stable"] == 0
    assert first["seeded_change"]["good_change_admission_rate"] >= 0.8
    assert first["merge_rebase"]["auto_merge_correctness"] == 1
    assert first["merge_rebase"]["missed_conflict_rate"] == 0
    assert first["rollout"]["rollback_detection_rate"] == 1


def test_published_results_match_the_evaluator() -> None:
    published = json.loads((Path(__file__).parents[1] / "eval" / "results.json").read_text())

    assert published == run_evaluation()
