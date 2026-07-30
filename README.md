# Lineage

Lineage is a deterministic mutation-control plane for behavior-defining artifacts.
It stores immutable content, computes typed structural diffs, separates proposals
from admission, gates changes, and activates admitted versions through audited
channel moves.

Lineage never calls a model, executes an artifact, deletes a version, or makes a
draft version visible to consumers.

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

