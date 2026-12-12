#!/usr/bin/env python3
"""Seed a running engine with real-shaped data and verify it after an upgrade.

Task 364, part 1. The engine under test runs the scripted provider
(MAX_PROVIDER=scripted, MAX_TEST_MODE=1); ``script`` prints the provider
script each phase needs, because the script is consumed per engine start
and the new build restarts it from turn one.

    seed_upgrade_data.py script old|new
    seed_upgrade_data.py check --base-url URL --token-file PATH \
        --expect-api N [--expect-build BUILD]
    seed_upgrade_data.py seed --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH --expect-api N
    seed_upgrade_data.py seed-schedules --base-url URL --token-file PATH \
        --manifest PATH --expect-api N
    seed_upgrade_data.py verify --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH --expect-api N \
        --tailnet-port PORT [--expect-build BUILD]
    seed_upgrade_data.py chat --base-url URL --token-file PATH \
        --manifest PATH --expect-api N

Seed fills the engine the way an owner's would be filled: a long and a
short conversation, approvals decided both ways, a finished, a stopped
and a failed run, an explicit Ask and Block in the permission policy,
goals, schedules (one switched off), both memory files, a paired second
device and a problem report, all from a fixed seed with no personal
data. The shell writes settings.json before the first start (a settings
PUT restarts the engine) and passes the API version each app expects,
read from that checkout's ApiCompatibility.swift; an engine reporting
another version is refused, as the app refuses it. The paired device's
token is written only to --paired-token-file (mode 0600), never into
the manifest or stdout. Verify re-reads everything, prints one line per
check plus a skip line for everything the smoke cannot cover, and exits
nonzero when any check fails. Chat runs one chat round end to end with
the test provider, after the manifest checks, because it adds a
message. The client, seed plan and manifest are in upgrade_client.py,
upgrade_data.py and upgrade_manifest.py.
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_client import ApiError, Client, build_matches, connect, http_status_json
from upgrade_data import (
    CHAT_REPLY,
    POLICY_CHOICES,
    REPORT_ID,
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
from upgrade_json import JsonObject, JsonShapeError, optional_text, parse
from upgrade_manifest import (
    Manifest,
    conversation_ids,
    manifest_from_json,
    manifest_to_json,
    row_differences,
)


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


def integer_option(args: argparse.Namespace, name: str) -> int:
    value: object = getattr(args, name)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise SystemExit(f"error: --{name.replace('_', '-')} is required")


def connect_args(args: argparse.Namespace) -> Client:
    return connect(
        string_option(args, "base_url"),
        read_text(string_option(args, "token_file")),
        integer_option(args, "expect_api"),
    )


def report(checks: list[Check]) -> int:
    """Print one line per check; the number of failures."""
    for check in checks:
        detail = f" ({check.detail})" if check.detail and not check.ok else ""
        print(f"{'ok' if check.ok else 'FAIL'} - {check.name}{detail}")
    return sum(0 if check.ok else 1 for check in checks)


def check(args: argparse.Namespace) -> int:
    """The app's health verdict on the version reply: the API version the
    app expects (connect refuses another) and the app's build-match rule."""
    client = connect_args(args)
    checks = [Check(f"version reports api_version {client.api_version}", True, "")]
    expect_build: object = args.expect_build
    if isinstance(expect_build, str):
        checks.append(
            Check(
                "version reports the expected build",
                build_matches(client.version, expect_build),
                f"expected {expect_build}, got "
                f"build {optional_text(client.version, 'engine_build')!r} "
                f"version {optional_text(client.version, 'engine_version')!r}",
            )
        )
    return 1 if report(checks) else 0


def seed(args: argparse.Namespace) -> int:
    client = connect_args(args)
    seed_conversations(client)
    seed_settings(client)
    paired_token = pair_device(client)
    body = file_report(client)
    manifest = replace(snapshot(client), report_body=body)
    write_manifest(string_option(args, "manifest"), manifest)
    token_path = Path(string_option(args, "paired_token_file"))
    token_path.write_text(paired_token)
    os.chmod(token_path, 0o600)
    print(
        f"seeded: {len(manifest.conversations)} conversations, "
        f"{sum(len(item.messages) for item in manifest.conversations)} messages, "
        f"{len(manifest.goals)} goals, {len(manifest.devices)} devices"
    )
    return 0


def seed_schedules_command(args: argparse.Namespace) -> int:
    """Add the schedules to an already seeded engine and refresh the manifest."""
    path = string_option(args, "manifest")
    before = read_manifest(path)
    client = connect_args(args)
    seed_schedules(client)
    refreshed = replace(snapshot(client), report_body=before.report_body)
    write_manifest(path, refreshed)
    print(f"seeded: {len(refreshed.schedules)} schedules")
    return 0


def _rows_check(name: str, before: list[JsonObject], now: list[JsonObject]) -> list[Check]:
    problems, added_fields = row_differences(before, now)
    checks = [Check(name, not problems, "; ".join(problems[:5]))]
    checks += [
        Check(f"new field {name.split()[0]}.{added} (added by the new engine)", True, "")
        for added in added_fields
    ]
    return checks


def _messages_check(before: Manifest, now: Manifest) -> list[Check]:
    now_by_id = {str(item.row.get("id")): item for item in now.conversations}
    problems: list[str] = []
    added_fields: set[str] = set()
    for item in before.conversations:
        current = now_by_id.get(str(item.row.get("id")))
        if current is None:
            continue  # the conversations check names the lost id
        order_before = [str(row.get("id")) for row in item.messages]
        order_now = [str(row.get("id")) for row in current.messages]
        if order_before != order_now:
            problems.append(
                f"conversation {str(item.row.get('id'))[:8]}: message order or count changed "
                f"({len(order_before)} -> {len(order_now)})"
            )
        found, added = row_differences(item.messages, current.messages)
        problems += found
        added_fields |= set(added)
    checks = [Check("messages unchanged", not problems, "; ".join(problems[:5]))]
    checks += [
        Check(f"new field messages.{added} (added by the new engine)", True, "")
        for added in sorted(added_fields)
    ]
    return checks


def _policy_checks(before: Manifest, now: Manifest) -> list[Check]:
    problems: list[str] = []
    if now.policy.revision != before.policy.revision:
        problems.append(f"revision {before.policy.revision} -> {now.policy.revision}")
    for category, choice in before.policy.choices.items():
        current = now.policy.choices.get(category)
        if current != choice:
            problems.append(f"category {category}: {choice} -> {current}")
    for category, choice in POLICY_CHOICES.items():
        if now.policy.choices.get(category) != choice:
            problems.append(f"explicit choice {category} is not {choice}")
    checks = [Check("explicit Ask/Block choices unchanged", not problems, "; ".join(problems[:5]))]
    for category in sorted(set(now.policy.choices) - set(before.policy.choices)):
        choice = now.policy.choices[category]
        checks.append(
            Check(
                f"new category {category} (inherit)",
                choice == "inherit",
                f"added with choice {choice}, not inherit",
            )
        )
    return checks


def _settings_check(before: Manifest, now: Manifest) -> Check:
    problems: list[str] = []
    if now.settings_problem != before.settings_problem:
        problems.append(
            f"settings file problem {before.settings_problem!r} -> {now.settings_problem!r}"
        )
    for key, value in before.settings_file.items():
        if now.settings_file.get(key) != value:
            problems.append(f"{key}: {value!r} -> {now.settings_file.get(key)!r}")
    return Check("settings.json values unchanged", not problems, "; ".join(problems[:5]))


def manifest_checks(before: Manifest, now: Manifest) -> list[Check]:
    schedules_enabled = sorted(row.get("enabled") is True for row in now.schedules)
    checks: list[Check] = []
    checks += _rows_check(
        "conversations unchanged",
        [item.row for item in before.conversations],
        [item.row for item in now.conversations],
    )
    checks += _messages_check(before, now)
    checks += _rows_check("approvals unchanged", before.approvals, now.approvals)
    checks += _policy_checks(before, now)
    checks += _rows_check("goals unchanged", before.goals, now.goals)
    schedule_checks = _rows_check("schedules unchanged", before.schedules, now.schedules)
    if schedules_enabled != [False, True]:
        schedule_checks[0] = Check(
            "schedules unchanged, one switched off",
            False,
            f"enabled flags {schedules_enabled}, expected one off and one on",
        )
    checks += schedule_checks
    checks += _rows_check("devices unchanged", before.devices, now.devices)
    checks.append(_settings_check(before, now))
    memory_problems = [
        f"{name}: {digest[:12]} -> {now.memory_sha256.get(name, '')[:12]}"
        for name, digest in before.memory_sha256.items()
        if now.memory_sha256.get(name) != digest
    ]
    checks.append(Check("memory files unchanged", not memory_problems, "; ".join(memory_problems)))
    return checks


def paired_token_authenticates(client: Client, token: str, tailnet_port: int) -> Check:
    """One protected request with the paired token on the tailnet
    listener, the surface the phone uses, at the expected API version."""
    headers = client.headers(token)
    try:
        http_status_json("GET", f"http://127.0.0.1:{tailnet_port}/v1/conversations", None, headers)
    except ApiError as error:
        return Check(
            "paired device token still authenticates on the tailnet listener", False, str(error)
        )
    return Check("paired device token still authenticates on the tailnet listener", True, "")


def report_survived(client: Client, before: Manifest) -> Check:
    """PUT the seeded report again: 200 means the intake already held
    it, 201 means the upgrade lost it and this PUT recreated it."""
    if before.report_body is None:
        return Check("problem report survived", False, "manifest holds no report body")
    try:
        status, _ = http_status_json(
            "PUT",
            f"{client.base_url}/v1/reports/{REPORT_ID}",
            before.report_body,
            client.headers(client.token),
        )
    except ApiError as error:
        return Check("problem report survived", False, str(error))
    return Check(
        "problem report survived",
        status == 200,
        f"re-PUT answered {status}, expected 200 (already held)",
    )


def verify(args: argparse.Namespace) -> int:
    before = read_manifest(string_option(args, "manifest"))
    client = connect_args(args)
    now = snapshot(client)
    checks = manifest_checks(before, now)
    checks.append(Check(f"version reports api_version {client.api_version}", True, ""))
    expect_build: object = args.expect_build
    if isinstance(expect_build, str):
        checks.append(
            Check(
                "version reports the new build",
                build_matches(client.version, expect_build),
                f"expected {expect_build}, got "
                f"build {optional_text(client.version, 'engine_build')!r} "
                f"version {optional_text(client.version, 'engine_version')!r}",
            )
        )
    paired = read_text(string_option(args, "paired_token_file"))
    checks.append(paired_token_authenticates(client, paired, integer_option(args, "tailnet_port")))
    checks.append(report_survived(client, before))
    failures = report(checks)
    for skip in before.skips:
        print(f"skip - {skip}")
    if failures:
        print(f"verify: {failures} check(s) failed")
        return 1
    print("verify: all checks passed")
    return 0


def chat(args: argparse.Namespace) -> int:
    """One chat round end to end with the test provider; it adds a message."""
    manifest = read_manifest(string_option(args, "manifest"))
    client = connect_args(args)
    conversation_id = conversation_ids(manifest)[1]
    run_id = send(client, conversation_id, "Seed chat after the upgrade.")
    message = wait_run(client, conversation_id, run_id, ("done", "error"))
    rows = messages(client, conversation_id)
    reply = optional_text(rows[-1], "text") if rows else ""
    state = optional_text(message, "run_state")
    return (
        1
        if report(
            [
                Check(
                    "chat round completes end to end",
                    state == "done" and reply == CHAT_REPLY,
                    f"state {state}, reply {reply!r}",
                )
            ]
        )
        else 0
    )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    script = sub.add_parser("script")
    script.add_argument("phase", choices=("old", "new"))
    for name in ("check", "seed", "seed-schedules", "verify", "chat"):
        part = sub.add_parser(name)
        part.add_argument("--base-url", required=True)
        part.add_argument("--token-file", required=True)
        part.add_argument("--expect-api", required=True, type=int)
        if name in ("check", "verify"):
            part.add_argument("--expect-build")
        if name in ("seed", "seed-schedules", "verify", "chat"):
            part.add_argument("--manifest", required=True)
        if name in ("seed", "verify"):
            part.add_argument("--paired-token-file", required=True)
        if name == "verify":
            part.add_argument("--tailnet-port", required=True, type=int)
    return root


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    command = string_option(args, "command")
    try:
        if command == "script":
            print(json.dumps(provider_script(string_option(args, "phase"))))
            return 0
        if command == "check":
            return check(args)
        if command == "seed":
            return seed(args)
        if command == "seed-schedules":
            return seed_schedules_command(args)
        if command == "chat":
            return chat(args)
        return verify(args)
    except (ApiError, JsonShapeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
