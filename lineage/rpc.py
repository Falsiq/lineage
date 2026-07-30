"""Strict model-free JSONL RPC façade."""

from __future__ import annotations

import base64
import json
from typing import Any, TextIO

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lineage.engine import LineageEngine

CONTRACT_VERSION = "1.0.0"


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_version: str
    request_id: str = Field(min_length=1, max_length=256)
    op: str
    payload: dict[str, Any]


def dispatch(engine: LineageEngine, raw: dict[str, Any]) -> dict[str, Any]:
    request_id = raw.get("request_id") if isinstance(raw, dict) else None
    try:
        request = Request.model_validate(raw)
        if request.contract_version != CONTRACT_VERSION:
            raise ValueError(f"unsupported contract version: {request.contract_version}")
        result = _execute(engine, request)
        return {
            "contract_version": CONTRACT_VERSION,
            "request_id": request.request_id,
            "ok": True,
            "result": result,
        }
    except (ValidationError, ValueError, RuntimeError, KeyError) as error:
        return {
            "contract_version": CONTRACT_VERSION,
            "request_id": request_id,
            "ok": False,
            "error": {
                "code": type(error).__name__,
                "message": str(error),
            },
        }


def _execute(engine: LineageEngine, request: Request) -> dict[str, Any]:
    if request.op == "resolve":
        allowed = {"subject", "run_id", "channel"}
        _require_keys(request.payload, {"subject", "run_id"}, allowed)
        return engine.resolve(
            request.payload["subject"],
            request.payload["run_id"],
            channel=request.payload.get("channel", "stable"),
        )
    if request.op == "content.get":
        _require_keys(request.payload, {"digest"}, {"digest"})
        body = engine.store.get_blob(request.payload["digest"])
        return {
            "digest": request.payload["digest"],
            "body_base64": base64.b64encode(body).decode("ascii"),
        }
    if request.op == "changes":
        _require_keys(request.payload, set(), {"after", "limit"})
        return engine.store.changes(
            after=request.payload.get("after"),
            limit=request.payload.get("limit", 100),
        )
    raise ValueError(f"unsupported operation: {request.op}")


def _require_keys(payload: dict[str, Any], required: set[str], allowed: set[str]) -> None:
    missing = required - set(payload)
    extra = set(payload) - allowed
    if missing:
        raise ValueError(f"missing payload keys: {sorted(missing)}")
    if extra:
        raise ValueError(f"unknown payload keys: {sorted(extra)}")


def serve(engine: LineageEngine, reader: TextIO, writer: TextIO) -> None:
    for line in reader:
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            response = {
                "contract_version": CONTRACT_VERSION,
                "request_id": None,
                "ok": False,
                "error": {"code": "JSONDecodeError", "message": str(error)},
            }
        else:
            response = dispatch(engine, raw)
        writer.write(json.dumps(response, sort_keys=True, separators=(",", ":")) + "\n")
        writer.flush()
