from __future__ import annotations

import base64
import json
import tomllib
from pathlib import Path

from lineage.canonical import canonical_json, digest_bytes

CONTRACT = Path(__file__).parents[1] / "contract" / "v1"


def test_all_contract_documents_are_valid_json() -> None:
    documents = list(CONTRACT.glob("*.schema.json"))

    assert len(documents) == 7
    for document in documents:
        parsed = json.loads(document.read_text())
        assert parsed["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert parsed["additionalProperties"] is False


def test_positive_fixtures_are_byte_stable_canonical_json() -> None:
    fixtures = list((CONTRACT / "fixtures").glob("*.json"))

    assert len(fixtures) == 5
    for fixture in fixtures:
        body = fixture.read_bytes()
        assert body == canonical_json(json.loads(body)) + b"\n"


def test_rpc_fixtures_pin_contract_version_and_request_ids() -> None:
    for name in ("resolve-response.json", "content-response.json", "changes-response.json"):
        fixture = json.loads((CONTRACT / "fixtures" / name).read_text())
        assert fixture["contract_version"] == "1.0.0"
        assert fixture["request_id"].startswith("fixture-")


def test_resolve_and_content_fixtures_form_a_coherent_positive_pair() -> None:
    fixtures = CONTRACT / "fixtures"
    resolved = json.loads((fixtures / "resolve-response.json").read_text())["result"]
    content = json.loads((fixtures / "content-response.json").read_text())["result"]
    decoded = base64.b64decode(content["body_base64"], validate=True)

    assert content["digest"] == digest_bytes(decoded)
    assert resolved["digest"] == content["digest"]


def test_manifest_pins_every_fixture_digest() -> None:
    manifest = tomllib.loads((CONTRACT.parent / "MANIFEST.toml").read_text())
    fixtures = CONTRACT / "fixtures"

    assert manifest["contract_version"] == "1.0.0"
    assert manifest["fixtures"] == {
        fixture.name: digest_bytes(fixture.read_bytes()) for fixture in fixtures.glob("*.json")
    }
