# Lineage implementation state

## Identity

- Authoritative design: `../lineage.md`
- Branch: `main`
- Python: 3.13+
- Contract: not yet published
- Status: bootstrap

## Current status

The Python package, `uv` environment, documentation topology, and CLI entry point
are being bootstrapped. Engine slices S1–S10 are pending on `feature/lineage-v0`.

## Public interfaces and storage

No stable engine interface or storage schema is published yet.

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
