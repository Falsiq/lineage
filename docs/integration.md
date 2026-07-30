# Integration

Consumers integrate through the CLI/RPC and versioned schemas in `contract/`.
Content bytes are exported through `content get`; consumers must not read the
private blob directory. `changes --after` supplies an ordered cursor-based feed.

The Conductor harness allocates a shared run ID and calls `resolve` before opening a
run. Strata may bind the returned digest. Post-run observations are appended outside
Conductor's authority boundary. Gate runners consume a one-shot request and return a
version-bound result; they never receive storage credentials.

The RPC envelope is:

```json
{"contract_version":"1.0.0","request_id":"...","op":"resolve","payload":{}}
```

Responses echo the request ID and contain exactly one `result` or `error`. Content is
base64 in RPC and raw bytes in `content get`. Change cursors are ledger record IDs and
are exclusive: the first returned record is strictly after the supplied cursor.

Consumers should vendor the positive fixtures under `contract/v1/fixtures/` and pin
the hashes from `contract/MANIFEST.toml`. Consumer-specific malformed examples remain
consumer-owned. Breaking fields require a new major contract version; no integration
may import `lineage` internals, follow `body_ref`, or depend on a sibling filesystem.
