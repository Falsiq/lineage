# Lineage contracts

Lineage owns semantically versioned JSON Schemas and canonical positive fixtures.
Consumers vendor exact fixtures and record the source version and SHA-256 digest in
their own compatibility manifest. Breaking changes require a new major contract
version; fixtures are byte-stable within a version.

Version 1.0.0 covers:

- strict RPC request and response envelopes;
- stable/canary resolution results;
- base64 content export, never private blob paths;
- the cursor-exclusive ordered change feed;
- behavioral gate-runner requests; and
- post-run observations.

`MANIFEST.toml` pins every positive fixture. Consumer-owned malformed and
unsupported examples belong in the consumer repository and must not be added here.
The resolve and content fixtures form one coherent integration pair: their digest
is the SHA-256 of the decoded `body_base64` bytes.
