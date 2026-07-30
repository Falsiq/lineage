from __future__ import annotations

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_engine_import_graph_has_no_models_network_clients_or_siblings() -> None:
    forbidden = {
        "aiohttp",
        "anthropic",
        "conductor",
        "falsiq",
        "httpx",
        "openai",
        "reaper",
        "requests",
        "strata",
        "urllib",
    }
    violations: list[str] = []
    for source in (ROOT / "lineage").glob("*.py"):
        tree = ast.parse(source.read_text(), filename=str(source))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                if name.split(".", 1)[0] in forbidden:
                    violations.append(f"{source.name}:{node.lineno}:{name}")

    assert violations == []


def test_runtime_dependencies_are_only_pydantic_and_pyyaml() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    dependency_names = {
        dependency.split(">=", 1)[0].split("==", 1)[0].lower()
        for dependency in project["dependencies"]
    }

    assert dependency_names == {"pydantic", "pyyaml"}
