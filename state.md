# Lineage implementation state

## Identity

- Component: Lineage diff and mutation engine
- Authoritative design: `../lineage.md`
- Current branch: `feature/lineage-v0`
- Base branch: `main` at `6ade173`
- Python floor: 3.13
- Package version: 0.1.0
- Public contract: 1.0.0
- Status: implemented; awaiting human review

## Completed and pending slices

All planned v0 slices are implemented:

- S1: append-only ledger, immutable blobs, version DAG, history, verification
- S2: six built-in and custom digest-pinned profiles, bounded safe parsing
- S3: typed scalar, set, sequence, and paragraph-scoped prose diffs
- S4: deterministic named-rule classification and intent mismatch facts
- S5: proposals, immutable revisions, disjoint rebase, exact-path conflicts
- S6: schema/policy/behavioral/review gates and draft-only admission
- S7: channel moves and length-prefixed deterministic canary resolution
- S8: observations, guarded promotion, automatic canary disable, explicit rollback
- S9: effect and proposer/class attribution reports plus gate alerts
- S10: deterministic seeded-change, merge/rebase, and rollout evaluation

No automated feature work remains in the accepted v0 plan. Broader evaluation,
production gate-runner integration, release, and deployment are intentionally pending.

## Public interfaces and storage

The `lineage` CLI exposes initialization, profiles, artifacts, version import,
proposal/rebase/classification, gates/admission, channels/resolve, observations,
promotion/rollback, effects/attribution/history, raw content export, ordered changes,
RPC, and integrity verification.

`lineage rpc` supports strict contract 1.0.0 operations for `resolve`, `content.get`,
and `changes`. Schemas, canonical positive fixtures, and SHA-256 fixture pins are in
`contract/`. The state directory contains `ledger.jsonl` and immutable
`blobs/sha256/`; private blob paths are not a consumer contract.

## Last verification

Verified locally on 2026-07-29 with `uv 0.11.14`, CPython 3.13.5, and CPython
3.14.3:

- `uv sync --locked --python 3.13` — passed
- `uv run lineage --version` — `lineage 0.1.0`
- `uv run --python 3.13 pytest -q tests/test_contracts.py` — 5 passed,
  including resolve/content digest coherence and manifest pins
- `uv run --python 3.13 pytest -q` — 54 passed
- `uv run --python 3.13 pytest -q --cov=lineage --cov-branch
  --cov-report=term-missing` — 54 passed, 79% total branch-aware coverage
- `uv run ruff check .` — passed
- `uv run ruff format --check .` — passed
- `uv run --python 3.13 python -m lineage.evaluation` — checked-in result matched;
  all registered kill criteria passed
- `uv build` — wheel and source distribution built; wheel contains built-in profiles
- `uv run --python 3.14 pytest -q` — 54 passed

The deterministic evaluation reports zero harmful admissions to stable, 100% seeded
harmful detection, 100% synthetic auto-merge correctness, zero missed conflicts, a
10.56% realized canary assignment for a configured 10%, planted-regression rollback,
and zero false rollback in the non-regressing synthetic stream. The synthetic corpus
is deliberately small and does not establish broad domain validity.

## Known risks, deviations, and release blockers

- Evaluation uses four seeded changes, two merge cases, and two rollout streams.
  A larger independently reviewed corpus is required before production claims.
- No production behavioral gate runner or live scenario set is bundled. Replay is
  the verified path; live execution requires explicit enablement and allowlisting.
- Policy is injected by the host as a digest-pinned value. A policy-file CLI loader
  and organizational approver directory are outside this v0 implementation.
- The engine does not claim causal effects outside deterministic canary assignment.
- No release, remote Git operation, package publication, or deployment was performed.

## Human reviewer instructions

From this repository:

```console
git switch feature/lineage-v0
git log --oneline main..HEAD
git diff --stat main...HEAD
uv sync --locked --python 3.13
uv run --python 3.13 pytest -q
uv run --python 3.13 pytest -q --cov=lineage --cov-branch \
  --cov-report=term-missing
uv run ruff check .
uv run ruff format --check .
uv run --python 3.13 python -m lineage.evaluation
uv build
uv run --python 3.14 pytest -q
```

Review `DECISIONS.md`, all files under `contract/`, the golden
`eval/results.json`, channel authority and rollback logic in `lineage/rollout.py`,
and admission/gate binding in `lineage/engine.py`. Confirm that a consumer vendors
contract fixtures rather than importing internals or following `body_ref`.

## Next steps

Automated:

1. Add consumer-owned negative fixtures in each integrating engine.
2. Keep the passing Conductor black-box process smoke in the local/CI integration matrix.
3. Expand the independently labeled seeded corpus and rerun S10 without relaxing
   thresholds.
4. Add an organization-specific replay gate runner and frozen scenario set.

Manual:

1. Review the feature commits and contract 1.0.0 fixtures.
2. Decide whether the synthetic evidence is sufficient to merge into `main`.
3. Approve any production policy, scenario corpus, canary salts, and gate runner.
4. Perform merge, remote push, package publication, and deployment if desired.
