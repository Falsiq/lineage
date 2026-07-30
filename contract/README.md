# Lineage contracts

Lineage owns semantically versioned JSON Schemas and canonical positive fixtures.
Consumers vendor exact fixtures and record the source version and SHA-256 digest in
their own compatibility manifest. Breaking changes require a new major contract
version; fixtures are byte-stable within a version.

