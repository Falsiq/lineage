# Decisions

## D001 — Supported Python and package workflow

The implementation requires Python 3.13 or newer, pins Python 3.13 for development,
and uses `uv` for locking, execution, and builds.

## D002 — YAML parsing

The v0 implementation includes PyYAML as an approved runtime dependency. YAML and
Markdown frontmatter are parsed with bounded `yaml.safe_load`; custom tags are not
accepted.

## D003 — Immutable proposal revisions

Rebase and proposal amendments create immutable `proposal_revision` records.
Gate results bind to a revision, profile digest, policy digest, scenario digest,
and runner version. A new revision cannot inherit prior gates.

## D004 — Public content and change-feed APIs

Consumers retrieve content through `lineage content get <digest>` and incremental
ledger facts through `lineage changes --after <cursor>`. Private blob paths are not
an integration contract.

