# Contributing

Use Python 3.13+ and `uv`; do not install dependencies with bare `pip`. Start a
behavior change with a focused pytest, implement the smallest deterministic
change, then run the owning tests and the full checks documented in `state.md`.

Durable storage is append-only. Public contract changes require versioned schemas,
positive fixtures, compatibility notes, and updates to `contract/README.md`.
Lineage must not import sibling engines, model SDKs, or network clients. YAML is
untrusted input and must be parsed with bounded `yaml.safe_load`.

Keep commits atomic and pair implementation with tests and documentation. Never
commit credentials, private transcripts, corpus material, rollout salts, or live
provider output.

