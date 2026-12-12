#!/usr/bin/env python3
"""Seed a running engine with real-shaped data and verify it after an upgrade.

Task 364, part 1. The engine under test runs the scripted provider
(MAX_PROVIDER=scripted, MAX_TEST_MODE=1); ``script`` prints the provider
script each phase needs, because the script is consumed per engine start
and the new build restarts it from turn one.

    seed_upgrade_data.py script old|new
    seed_upgrade_data.py seed --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH [--skip-schedules]
    seed_upgrade_data.py seed-schedules --base-url URL --token-file PATH --manifest PATH
    seed_upgrade_data.py verify --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH [--expect-build BUILD] [--chat]

Seed fills the engine the way an owner's would be filled: a long and a
short conversation, approvals decided both ways, a finished, a stopped
and a failed run, an explicit Ask and Block in the permission policy,
goals, schedules (one switched off), both memory files, a paired second
device and a problem report, all from a fixed seed with no personal
data. There is no attachment API yet (task 248), so attachments cannot
be seeded through the public API; the manifest records that instead of
pretending. The paired device's token is written only to
--paired-token-file (mode 0600), never into the manifest or stdout.
Verify re-reads everything, prints one line per check, and exits
nonzero when any check fails; --chat then runs one chat round end to
end with the test provider, after the manifest checks, because it adds
a message. The client, seed plan and manifest are in upgrade_client.py,
upgrade_data.py and upgrade_manifest.py.
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_client import ApiError, Client, connect, http_json
from upgrade_data import (
    CHAT_REPLY,
    POLICY_CHOICES,
    file_report,
    messages,
    pair_device,
    provider_script,
    seed_conversations,
    seed_schedules,
    seed_settings,
    send,
    snapshot,
    wait_run,
)
from upgrade_json import JsonShapeError, as_object, optional_text, parse
from upgrade_manifest import Manifest, manifest_from_json, manifest_to_json


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def read_text(path: str) -> str:
    return Path(path).read_text().strip()


def write_manifest(path: str, manifest: Manifest) -> None:
    Path(path).write_text(json.dumps(manifest_to_json(manifest), indent=2, sort_keys=True) + "\n")


def read_manifest(path: str) -> Manifest:
    return manifest_from_json(parse(Path(path).read_text()))


def string_option(args: argparse.Namespace, name: str) -> str:
    value: object = getattr(args, name)
    if isinstance(value, str):
        return value
    raise SystemExit(f"error: --{name.replace('_', '-')} is required")


def flag_option(args: argparse.Namespace, name: str) -> bool:
    value: object = getattr(args, name)
    return value is True


def report(checks: list[Check]) -> int:
    """Print one line per check; the number of failures."""
    for check in checks:
        detail = f" ({check.detail})" if check.detail and not check.ok else ""
        print(f"{'ok' if check.ok else 'FAIL'} - {check.name}{detail}")
    return sum(0 if check.ok else 1 for check in checks)


def seed(args: argparse.Namespace) -> int:
    client = connect(string_option(args, "base_url"), read_text(string_option(args, "token_file")))
    conversation_ids = seed_conversations(client)
    seed_settings(client)
    if not flag_option(args, "skip_schedules"):
        seed_schedules(client)
    paired_token = pair_device(client)
    file_report(client)
    manifest = snapshot(client, conversation_ids)
    write_manifest(string_option(args, "manifest"), manifest)
    token_path = Path(string_option(args, "paired_token_file"))
    token_path.write_text(paired_token)
    os.chmod(token_path, 0o600)
    counts = manifest.counts
    print(
        f"seeded: {counts.conversations} conversations, {counts.messages} messages, "
        f"{counts.goals} goals, {counts.schedules} schedules, {counts.devices} devices"
    )
    return 0


def seed_schedules_command(args: argparse.Namespace) -> int:
    """Add the schedules to an already seeded engine and refresh the manifest."""
    path = string_option(args, "manifest")
    manifest = read_manifest(path)
    client = connect(string_option(args, "base_url"), read_text(string_option(args, "token_file")))
    seed_schedules(client)
    refreshed = snapshot(client, [item.id for item in manifest.conversations])
    write_manifest(path, refreshed)
    print(f"seeded: {refreshed.counts.schedules} schedules")
    return 0


def paired_token_authenticates(client: Client, token: str) -> bool:
    headers = client.headers(token)
    try:
        version = as_object(http_json("GET", client.base_url + "/v1/version", None, headers))
    except ApiError:
        return False
    return version.get("api_version") == client.api_version


def manifest_checks(before: Manifest, now: Manifest) -> list[Check]:
    checks = [
        Check(
            "conversation count",
            now.counts.conversations == before.counts.conversations,
            f"{before.counts.conversations} -> {now.counts.conversations}",
        )
    ]
    for old, new in zip(before.conversations, now.conversations, strict=True):
        checks.append(
            Check(
                f"transcript {old.id[:8]} unchanged",
                old == new,
                f"{old.messages} -> {new.messages} messages",
            )
        )
    checks += [
        Check(
            "message count",
            now.counts.messages == before.counts.messages,
            f"{before.counts.messages} -> {now.counts.messages}",
        ),
        Check("approvals unchanged", now.approvals == before.approvals, ""),
        Check(
            "explicit Ask/Block choices unchanged",
            all(now.policy.choices.get(k) == v for k, v in POLICY_CHOICES.items())
            and now.policy == before.policy,
            "",
        ),
        Check("goals unchanged", now.goals_sha256 == before.goals_sha256, ""),
        Check(
            "schedules unchanged, one switched off",
            now.schedules_sha256 == before.schedules_sha256
            and now.schedules_enabled == [False, True],
            "",
        ),
        Check("memory files unchanged", now.memory_sha256 == before.memory_sha256, ""),
        Check("devices unchanged", now.devices == before.devices, ""),
    ]
    return checks


def verify(args: argparse.Namespace) -> int:
    before = read_manifest(string_option(args, "manifest"))
    client = connect(string_option(args, "base_url"), read_text(string_option(args, "token_file")))
    now = snapshot(client, [item.id for item in before.conversations])
    checks = manifest_checks(before, now)
    expect_build: object = args.expect_build
    if isinstance(expect_build, str):
        build = optional_text(client.version, "engine_build")
        checks.append(Check("version reports the new build", build == expect_build, f"got {build}"))
    paired = read_text(string_option(args, "paired_token_file"))
    checks.append(
        Check(
            "paired device token still authenticates",
            paired_token_authenticates(client, paired),
            "",
        )
    )
    failures = report(checks)
    if failures:
        print(f"verify: {failures} check(s) failed")
        return 1
    if flag_option(args, "chat") and report([chat_round(client, before)]):
        return 1
    print("verify: all checks passed")
    return 0


def chat_round(client: Client, manifest: Manifest) -> Check:
    """One chat round end to end with the test provider; it adds a message."""
    conversation_id = manifest.conversations[1].id
    run_id = send(client, conversation_id, "Seed chat after the upgrade.")
    message = wait_run(client, conversation_id, run_id, ("done", "error"))
    rows = messages(client, conversation_id)
    reply = optional_text(rows[-1], "text") if rows else ""
    state = optional_text(message, "run_state")
    return Check(
        "chat round completes end to end",
        state == "done" and reply == CHAT_REPLY,
        f"state {state}, reply {reply!r}",
    )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    script = sub.add_parser("script")
    script.add_argument("phase", choices=("old", "new"))
    for name in ("seed", "seed-schedules", "verify"):
        part = sub.add_parser(name)
        part.add_argument("--base-url", required=True)
        part.add_argument("--token-file", required=True)
        part.add_argument("--manifest", required=True)
        part.add_argument("--paired-token-file", required=name != "seed-schedules")
        if name == "seed":
            part.add_argument("--skip-schedules", action="store_true")
        if name == "verify":
            part.add_argument("--expect-build")
            part.add_argument("--chat", action="store_true")
    return root


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    command = string_option(args, "command")
    try:
        if command == "script":
            print(json.dumps(provider_script(string_option(args, "phase"))))
            return 0
        if command == "seed":
            return seed(args)
        if command == "seed-schedules":
            return seed_schedules_command(args)
        return verify(args)
    except (ApiError, JsonShapeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
