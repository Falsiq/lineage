# Operations

Initialize a state directory with `lineage init --state <directory>`. The ledger and
blobs should be backed up together. `lineage verify` recomputes record and blob
digests, checks parent links, and validates channel targets. Rebuildable in-memory
views are reconstructed from the ledger at process start.

Behavioral gate execution is replay-only by default. Live providers require an
explicit enable flag and executable allowlist, are denied in CI, receive one
canonical JSON request on standard input, and are outside the engine process.
Provider output and execution time are bounded. A corrupt or partial final JSONL
line is ignored during recovery; invalid complete records fail closed.

See `state.md` for exact verification commands and current limitations.
