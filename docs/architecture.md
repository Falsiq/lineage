# Architecture

Lineage owns an append-only JSONL ledger and a content-addressed blob store. Records
describe artifacts, immutable versions, proposals and their revisions, deterministic
classifications, gate results, admissions, channel moves, observations, and alerts.
Rebuildable indexes are derived from the ledger.

Only a channel move changes behavior. Admission creates an immutable version on the
draft channel; consumers can resolve stable content or a deterministic canary
assignment, never draft content. External systems may propose content or run a
behavioral gate, but Lineage remains model-free and does not execute artifacts.

