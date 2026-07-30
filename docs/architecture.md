# Architecture

![Lineage mutation-control architecture](architecture.svg)

Lineage owns an append-only JSONL ledger and a content-addressed blob store. Records
describe artifacts, immutable versions, proposals and their revisions, deterministic
classifications, gate results, admissions, channel moves, observations, and alerts.
Rebuildable indexes are derived from the ledger.

Profiles are digest-pinned TOML data. Six built-ins cover definitions, skills,
prompts, policies, templates, and checklists; custom profiles are ledger records.
Parsing is bounded, YAML uses `safe_load`, and malformed structure degrades to one
prose field at high risk. Normalized fields drive scalar, set, sequence, and
paragraph-scoped prose diffs. Classification is a named table-driven rule result.

Each proposal revision binds a full target, base, typed diff, and classification.
Rebase applies only field-disjoint changes to the new head and emits a new revision;
overlap records exact conflict paths. Schema and policy gates are universal.
Behavioral and review requirements follow computed risk, not proposer intent. Gate
facts bind the revision, profile, policy, scenarios, and runner version.

Only a channel move changes behavior. Admission creates an immutable version on the
draft channel; consumers can resolve stable content or a deterministic canary
assignment, never draft content. External systems may propose content or run a
behavioral gate, but Lineage remains model-free and does not execute artifacts.

Canary assignment hashes length-prefixed salt, subject, and shared run ID so tuple
boundaries cannot collide. Guard regressions disable the overlay automatically;
promotion remains human-authorized and moves the stable pointer only after sample,
guard, and declared-effect checks. Post-promotion rollback is an explicit pointer
move.

The CLI and strict JSONL RPC are adapters over the same engine. Sibling engines are
never imported. The public content export and ordered change feed are the only
supported ways for a host to read version bytes and incremental facts.
