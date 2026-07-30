# Lineage

Lineage is a deterministic mutation-control plane for behavior-defining artifacts.
It stores immutable content, computes typed structural diffs, separates proposals
from admission, gates changes, and activates admitted versions through audited
channel moves.

Lineage never calls a model, executes an artifact, deletes a version, or makes a
draft version visible to consumers.

![Lineage mutation-control architecture](docs/architecture.svg)

## Development

Lineage requires Python 3.13 or newer and uses `uv` exclusively:

```console
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv build
```

The command-line entry point is `uv run lineage`. See
[`docs/architecture.md`](docs/architecture.md), [`docs/operations.md`](docs/operations.md),
and [`docs/integration.md`](docs/integration.md) for the system boundaries and
operational contract. Current implementation status and reviewer instructions
are maintained in [`state.md`](state.md).

## Quick start

```console
uv run lineage --state demo-state init
uv run lineage --state demo-state artifact add \
  --subject prompt:welcome --profile prompt --owner team:product --actor human:owner
printf 'Welcome.' > /tmp/welcome.txt
uv run lineage --state demo-state version add \
  --subject prompt:welcome --file /tmp/welcome.txt --actor human:owner
uv run lineage --state demo-state channel set \
  --subject prompt:welcome --channel stable --digest sha256:... --actor human:owner
uv run lineage --state demo-state resolve \
  --subject prompt:welcome --run run-123
```

Every mutating command requires an actor. `propose` does not change live behavior;
`admit` creates a draft version; only `channel set`, `promote`, or `rollback` moves
a live pointer. Behavioral gates use digest-keyed replay fixtures unless a live
runner is explicitly enabled and allowlisted in library code.

## Public interfaces

- `lineage content get <digest>` exports content without exposing private storage.
- `lineage changes --after <record-id>` returns an ordered, exclusive change feed.
- `lineage rpc` serves strict one-request/one-response JSONL operations for
  `resolve`, `content.get`, and `changes`.
- `lineage verify` checks ledger, blob, DAG, and channel integrity.
- `uv run python -m lineage.evaluation` reruns the deterministic S10 benchmark.

Published JSON Schemas, canonical fixtures, and fixture digests are in `contract/`.
