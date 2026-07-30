# Integration

Consumers integrate through the CLI/RPC and versioned schemas in `contract/`.
Content bytes are exported through `content get`; consumers must not read the
private blob directory. `changes --after` supplies an ordered cursor-based feed.

The Conductor harness allocates a shared run ID and calls `resolve` before opening a
run. Strata may bind the returned digest. Post-run observations are appended outside
Conductor's authority boundary. Gate runners consume a one-shot request and return a
version-bound result; they never receive storage credentials.

