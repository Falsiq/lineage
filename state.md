# Lineage implementation state

## Identity

- Authoritative design: `../lineage.md`
- Branch: `main`
- Python: 3.13+
- Contract: not yet published
- Status: in progress

## Current status

The Python package and documentation topology are bootstrapped. S1–S9 are
implemented on `feature/lineage-v0`; S10 and public contracts are pending.

## Public interfaces and storage

S1 provides the append-only JSONL ledger, immutable SHA-256 blob store,
artifact/version facts, parent-DAG history, ordered change feed, and integrity
verification. Six digest-pinned profiles provide bounded parsing and safe YAML,
canonical normalization, typed scalar/set/sequence/prose diffs, and deterministic
risk classification with named rules. Proposals have immutable revisions, safe
field-disjoint rebases, exact-path conflicts, revision-bound gates, replay-first
behavioral providers, and draft-only admission. Contracts are not yet published.
Stable/canary channel resolution uses length-prefixed SHA-256 assignment, observations
drive asymmetric automatic canary rollback, human promotion checks samples, guards,
and expected effects, and reports label randomized versus observational evidence.
Attribution exposes proposer mismatch, gate-failure, admission, and rollback rates.

## Verification

Bootstrap verified on 2026-07-29 with `uv 0.11.14` and CPython 3.13.5:

- `uv sync --locked --python 3.13`
- `uv run --python 3.13 pytest -q` — 2 passed
- `uv run ruff check .` — passed
- `uv run ruff format --check .` — passed
- `uv build` — wheel and source distribution built

## Risks and deferred work

All behavioral functionality remains pending. No release or deployment is authorized.

## Human review

From this directory:

```console
git status --short --branch
uv sync --locked
uv run --python 3.13 pytest -q
uv run ruff check .
```

## Next steps

Automated: implement S1–S10, contracts, evaluation, and compatibility tests.

Manual: review the feature branch and decide whether to merge. Publishing,
deployment, and remote Git operations remain human-only.
