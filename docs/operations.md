# Operations

Initialize a state directory with `lineage init --state <directory>`. The ledger and
blobs should be backed up together. `lineage verify` recomputes record and blob
digests, checks parent links, and validates channel targets. Rebuildable in-memory
views are reconstructed from the ledger at process start.

The global option precedes the command:

```console
uv run lineage --state /srv/lineage init
uv run lineage --state /srv/lineage verify
uv run lineage --state /srv/lineage changes --after 01J...
```

Backups must snapshot `ledger.jsonl` and `blobs/sha256/` together. A final
non-newline-terminated record is treated as a crashed append and ignored; a malformed
complete record fails startup. Restore into a new directory, run `verify`, and only
then redirect consumers. Never edit the ledger or a blob in place.

Behavioral gate execution is replay-only by default. Live providers require an
explicit enable flag and executable allowlist, are denied in CI, receive one
canonical JSON request on standard input, and are outside the engine process.
Provider output and execution time are bounded. A corrupt or partial final JSONL
line is ignored during recovery; invalid complete records fail closed.

Canary regression automatically disables only the canary overlay. Promotion is
human-authorized. A rollback after promotion is explicit:

```console
uv run lineage --state /srv/lineage rollback \
  --subject skill:invoice-review --actor human:reviewer
```

Troubleshooting starts with `verify`, then `history --subject`, `changes --after`,
and the relevant proposal classification/gate facts. See `state.md` for exact
development verification commands and current limitations.
