from __future__ import annotations

import base64
from pathlib import Path

from lineage.cli import main
from lineage.engine import LineageEngine
from lineage.models import AuthorKind
from lineage.rpc import dispatch


def _engine(tmp_path: Path) -> tuple[LineageEngine, str]:
    engine = LineageEngine.init(tmp_path)
    engine.add_artifact("template:mail", "template", "team:product", actor="human:owner")
    version = engine.import_version(
        "template:mail",
        b"Hello.",
        actor="human:owner",
        author_kind=AuthorKind.HUMAN,
    )
    engine.set_channel(
        "template:mail",
        "stable",
        version["content_digest"],
        actor="human:owner",
    )
    return engine, version["content_digest"]


def test_cli_content_get_exports_bytes_not_private_path(tmp_path: Path, capfd) -> None:
    _, digest = _engine(tmp_path)

    assert main(["--state", str(tmp_path), "content", "get", digest]) == 0

    stdout, _ = capfd.readouterr()
    assert stdout == "Hello."


def test_cli_changes_feed_is_cursor_exclusive(tmp_path: Path, capfd) -> None:
    engine, _ = _engine(tmp_path)
    cursor = engine.store.records[0]["id"]

    assert main(["--state", str(tmp_path), "changes", "--after", cursor, "--limit", "1"]) == 0

    stdout, _ = capfd.readouterr()
    assert engine.store.records[1]["id"] in stdout
    assert engine.store.records[0]["id"] not in stdout


def test_rpc_resolve_and_content_round_trip(tmp_path: Path) -> None:
    engine, digest = _engine(tmp_path)
    resolved = dispatch(
        engine,
        {
            "contract_version": "1.0.0",
            "request_id": "request-1",
            "op": "resolve",
            "payload": {"subject": "template:mail", "run_id": "run-1"},
        },
    )
    content = dispatch(
        engine,
        {
            "contract_version": "1.0.0",
            "request_id": "request-2",
            "op": "content.get",
            "payload": {"digest": digest},
        },
    )

    assert resolved["ok"] is True
    assert resolved["result"]["digest"] == digest
    assert base64.b64decode(content["result"]["body_base64"]) == b"Hello."


def test_rpc_rejects_unknown_fields_and_echoes_request_id(tmp_path: Path) -> None:
    engine, _ = _engine(tmp_path)

    response = dispatch(
        engine,
        {
            "contract_version": "1.0.0",
            "request_id": "request-bad",
            "op": "resolve",
            "payload": {
                "subject": "template:mail",
                "run_id": "run-1",
                "surprise": True,
            },
        },
    )

    assert response["ok"] is False
    assert response["request_id"] == "request-bad"
    assert "unknown payload keys" in response["error"]["message"]


def test_custom_profile_is_digest_pinned_and_reloads(tmp_path: Path) -> None:
    engine = LineageEngine.init(tmp_path)
    engine.add_profile(
        b'name = "runbook"\nformat = "yaml"\n'
        b'[fields]\nsteps = { type = "seq", semantics = "procedure" }\n',
        actor="human:owner",
    )

    reloaded = LineageEngine(engine.store.__class__(tmp_path))

    assert reloaded.profiles["runbook"].digest.startswith("sha256:")
