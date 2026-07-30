"""Replay-first one-shot behavioral gate provider."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

from lineage.canonical import canonical_json, digest_json
from lineage.models import GateVerdict

MAX_PROVIDER_OUTPUT = 1_048_576


class ProviderError(RuntimeError):
    """Raised when a provider is unavailable, unsafe, or malformed."""


class ProviderResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: GateVerdict
    evidence: dict[str, Any]
    runner: str
    runner_version: str


@dataclass
class BehavioralGateRunner:
    _fixtures: dict[str, dict[str, Any]] | None = None
    _command: list[str] | None = None
    _timeout_seconds: float = 30.0

    @classmethod
    def replay(cls, fixtures: dict[str, dict[str, Any]]) -> BehavioralGateRunner:
        return cls(_fixtures=dict(fixtures))

    @classmethod
    def live(
        cls,
        command: list[str],
        *,
        allowlist: set[str],
        enabled: bool = False,
        timeout_seconds: float = 30.0,
    ) -> BehavioralGateRunner:
        if not enabled:
            raise ProviderError("live gate execution must be explicitly enabled")
        if os.environ.get("CI"):
            raise ProviderError("live gate execution is denied in CI")
        if not command or command[0] not in allowlist:
            raise ProviderError("gate runner executable is not allowlisted")
        return cls(_command=list(command), _timeout_seconds=timeout_seconds)

    @staticmethod
    def request_digest(request: dict[str, Any]) -> str:
        return digest_json(request)

    def run(self, request: dict[str, Any]) -> ProviderResponse:
        if self._fixtures is not None:
            key = self.request_digest(request)
            try:
                payload = self._fixtures[key]
            except KeyError as error:
                raise ProviderError(f"missing replay fixture: {key}") from error
            return ProviderResponse.model_validate(payload)
        if self._command is None:
            raise ProviderError("provider is not configured")
        try:
            completed = subprocess.run(
                self._command,
                input=canonical_json(request) + b"\n",
                capture_output=True,
                check=False,
                timeout=self._timeout_seconds,
                env={"PATH": os.environ.get("PATH", "")},
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ProviderError(f"gate runner failed: {error}") from error
        if len(completed.stdout) > MAX_PROVIDER_OUTPUT:
            raise ProviderError("gate runner output exceeds maximum size")
        if completed.returncode != 0:
            raise ProviderError(f"gate runner exited with status {completed.returncode}")
        try:
            payload = json.loads(completed.stdout)
            return ProviderResponse.model_validate(payload)
        except (ValueError, TypeError) as error:
            raise ProviderError("gate runner returned malformed JSON") from error
