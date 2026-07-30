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

## D005 — Canary assignment encoding

Assignment is SHA-256 over three individually eight-byte-length-prefixed UTF-8
values: salt, subject, and shared run ID. The first unsigned 64 bits are compared to
the configured fraction. This removes concatenation ambiguity and is deterministic
across replicas.

## D006 — Canary rollback scope

A guard regression appends a canary channel move with no active canary metadata,
which disables the overlay without changing stable. Promotion is still
human-authorized. Once promoted, rollback is explicit because v0 defines no
post-promotion comparison window.

## D007 — Contract packaging

The repository-root `contract/` directory is authoritative for schemas and fixtures.
It is reviewed and vendored independently from the Python wheel; consumers must not
infer a contract from Python implementation models.
