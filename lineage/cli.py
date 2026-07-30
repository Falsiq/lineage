"""Command-line interface for Lineage."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from lineage import __version__
from lineage.canonical import canonical_json
from lineage.diffing import typed_diff
from lineage.engine import LineageEngine
from lineage.models import AuthorKind
from lineage.profiles import parse_content
from lineage.rpc import serve
from lineage.store import LineageStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lineage", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--state",
        type=Path,
        default=Path(os.environ.get("LINEAGE_STATE_ROOT", ".lineage")),
        help="Lineage state directory",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")

    profile = commands.add_parser("profile")
    profile_commands = profile.add_subparsers(dest="profile_command", required=True)
    profile_commands.add_parser("list")
    profile_show = profile_commands.add_parser("show")
    profile_show.add_argument("name")
    profile_add = profile_commands.add_parser("add")
    profile_add.add_argument("file", type=Path)
    profile_add.add_argument("--actor", required=True)

    artifact = commands.add_parser("artifact")
    artifact_commands = artifact.add_subparsers(dest="artifact_command", required=True)
    artifact_add = artifact_commands.add_parser("add")
    artifact_add.add_argument("--subject", required=True)
    artifact_add.add_argument("--profile", required=True)
    artifact_add.add_argument("--owner", required=True)
    artifact_add.add_argument("--actor", required=True)

    version = commands.add_parser("version")
    version_commands = version.add_subparsers(dest="version_command", required=True)
    version_add = version_commands.add_parser("add")
    version_add.add_argument("--subject", required=True)
    version_add.add_argument("--file", type=Path, required=True)
    version_add.add_argument("--parent", action="append")
    version_add.add_argument("--actor", required=True)
    version_add.add_argument(
        "--author-kind", choices=[kind.value for kind in AuthorKind], default="human"
    )

    propose = commands.add_parser("propose")
    propose.add_argument("--subject", required=True)
    propose.add_argument("--file", type=Path, required=True)
    propose.add_argument("--base")
    propose.add_argument(
        "--intent",
        choices=["corrective", "additive", "restrictive", "refactor", "unknown"],
        required=True,
    )
    propose.add_argument("--rationale", required=True)
    propose.add_argument("--actor", required=True)
    propose.add_argument(
        "--proposer-kind", choices=[kind.value for kind in AuthorKind], default="human"
    )

    diff = commands.add_parser("diff")
    diff.add_argument("before")
    diff.add_argument("after")

    classify = commands.add_parser("classify")
    classify.add_argument("--proposal", required=True)

    rebase = commands.add_parser("rebase")
    rebase.add_argument("--proposal", required=True)
    rebase.add_argument("--actor", required=True)

    gate = commands.add_parser("gate")
    gate_commands = gate.add_subparsers(dest="gate_command", required=True)
    gate_run = gate_commands.add_parser("run")
    gate_run.add_argument("--proposal", required=True)
    gate_run.add_argument("--gate", choices=["schema", "policy", "review"], required=True)
    gate_run.add_argument("--actor", required=True)

    admit = commands.add_parser("admit")
    admit.add_argument("--proposal", required=True)
    admit.add_argument("--actor", required=True)
    admit.add_argument("--authority", choices=["human", "policy"], default="human")

    channel = commands.add_parser("channel")
    channel_commands = channel.add_subparsers(dest="channel_command", required=True)
    channel_set = channel_commands.add_parser("set")
    channel_set.add_argument("--subject", required=True)
    channel_set.add_argument("--channel", required=True)
    channel_set.add_argument("--digest", required=True)
    channel_set.add_argument("--actor", required=True)
    channel_set.add_argument("--fraction", type=float)
    channel_set.add_argument("--salt")

    resolve = commands.add_parser("resolve")
    resolve.add_argument("--subject", required=True)
    resolve.add_argument("--run", required=True)
    resolve.add_argument("--channel", default="stable")

    observe = commands.add_parser("observe")
    observe.add_argument("-f", "--file", default="-")
    observe.add_argument("--actor", required=True)

    promote = commands.add_parser("promote")
    promote.add_argument("--subject", required=True)
    promote.add_argument("--actor", required=True)

    rollback = commands.add_parser("rollback")
    rollback.add_argument("--subject", required=True)
    rollback.add_argument("--to")
    rollback.add_argument("--actor", required=True)

    effect = commands.add_parser("effect")
    effect.add_argument("--subject", required=True)
    effect.add_argument("--version", required=True)

    commands.add_parser("attribution")

    history = commands.add_parser("history")
    history.add_argument("--subject", required=True)

    content = commands.add_parser("content")
    content_commands = content.add_subparsers(dest="content_command", required=True)
    content_get = content_commands.add_parser("get")
    content_get.add_argument("digest")

    changes = commands.add_parser("changes")
    changes.add_argument("--after")
    changes.add_argument("--limit", type=int, default=100)

    commands.add_parser("verify")
    commands.add_parser("rpc")
    return parser


def _emit(value: Any) -> None:
    sys.stdout.buffer.write(canonical_json(value) + b"\n")


def _engine(state: Path) -> LineageEngine:
    return LineageEngine(LineageStore(state))


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    if arguments.command == "init":
        LineageStore.init(arguments.state)
        _emit({"state": str(arguments.state.resolve()), "status": "initialized"})
        return 0
    engine = _engine(arguments.state)
    command = arguments.command
    if command == "profile":
        if arguments.profile_command == "list":
            _emit({"profiles": engine.profiles.names()})
        elif arguments.profile_command == "add":
            _emit(engine.add_profile(arguments.file.read_bytes(), actor=arguments.actor))
        else:
            profile = engine.profiles[arguments.name]
            _emit(
                {
                    "name": profile.name,
                    "format": profile.format,
                    "digest": profile.digest,
                    "fields": {
                        name: {"type": spec.type, "semantics": spec.semantics}
                        for name, spec in profile.fields.items()
                    },
                }
            )
    elif command == "artifact":
        _emit(
            engine.add_artifact(
                arguments.subject,
                arguments.profile,
                arguments.owner,
                actor=arguments.actor,
            )
        )
    elif command == "version":
        _emit(
            engine.import_version(
                arguments.subject,
                arguments.file.read_bytes(),
                parents=arguments.parent,
                actor=arguments.actor,
                author_kind=AuthorKind(arguments.author_kind),
            )
        )
    elif command == "propose":
        _emit(
            engine.propose(
                arguments.subject,
                arguments.file.read_bytes(),
                base=arguments.base,
                actor=arguments.actor,
                proposer_kind=AuthorKind(arguments.proposer_kind),
                intent=arguments.intent,
                rationale=arguments.rationale,
            )
        )
    elif command == "diff":
        before_version = engine.store.versions[arguments.before]
        after_version = engine.store.versions[arguments.after]
        if before_version["subject"] != after_version["subject"]:
            raise ValueError("versions belong to different subjects")
        profile = engine.profile_for_subject(before_version["subject"])
        before = parse_content(profile, engine.store.get_blob(arguments.before))
        after = parse_content(profile, engine.store.get_blob(arguments.after))
        _emit(typed_diff(before, after, profile))
    elif command == "classify":
        revision = engine.current_revision(arguments.proposal)
        _emit(engine.classification_for(revision["id"]))
    elif command == "rebase":
        _emit(engine.rebase(arguments.proposal, actor=arguments.actor))
    elif command == "gate":
        _emit(engine.run_gate(arguments.proposal, arguments.gate, actor=arguments.actor))
    elif command == "admit":
        _emit(
            engine.admit(
                arguments.proposal,
                actor=arguments.actor,
                authority=arguments.authority,
            )
        )
    elif command == "channel":
        _emit(
            engine.set_channel(
                arguments.subject,
                arguments.channel,
                arguments.digest,
                actor=arguments.actor,
                fraction=arguments.fraction,
                salt=arguments.salt,
            )
        )
    elif command == "resolve":
        _emit(
            engine.resolve(
                arguments.subject,
                arguments.run,
                channel=arguments.channel,
            )
        )
    elif command == "observe":
        if arguments.file == "-":
            payload = json.load(sys.stdin)
        else:
            payload = json.loads(Path(arguments.file).read_text())
        _emit(engine.observe(payload, actor=arguments.actor))
    elif command == "promote":
        _emit(engine.promote(arguments.subject, actor=arguments.actor))
    elif command == "rollback":
        _emit(
            engine.rollback(
                arguments.subject,
                actor=arguments.actor,
                to_digest=arguments.to,
            )
        )
    elif command == "effect":
        _emit(engine.effect(arguments.subject, arguments.version))
    elif command == "attribution":
        _emit(engine.attribution())
    elif command == "history":
        _emit({"subject": arguments.subject, "versions": engine.store.history(arguments.subject)})
    elif command == "content":
        sys.stdout.buffer.write(engine.store.get_blob(arguments.digest))
    elif command == "changes":
        _emit(engine.store.changes(after=arguments.after, limit=arguments.limit))
    elif command == "verify":
        errors = engine.store.verify()
        _emit({"ok": not errors, "errors": errors})
        return int(bool(errors))
    elif command == "rpc":
        serve(engine, sys.stdin, sys.stdout)
    else:  # pragma: no cover - argparse guarantees a known command
        raise AssertionError(command)
    return 0
