#!/usr/bin/env python3
"""Seed a running engine with real-shaped data and verify it after an upgrade.

Task 364, part 1. The engine under test runs the scripted provider
(MAX_PROVIDER=scripted, MAX_TEST_MODE=1); ``script`` prints the provider
script each phase needs, because the script is consumed per engine start
and the new build restarts it from turn one.

    seed_upgrade_data.py script old|new
    seed_upgrade_data.py check --base-url URL --token-file PATH \
        --expect-api N --expect-build BUILD
    seed_upgrade_data.py seed --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH --expect-api N \
        --data-dir PATH
    seed_upgrade_data.py seed-schedules --base-url URL --token-file PATH \
        --manifest PATH --expect-api N
    seed_upgrade_data.py verify --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH --expect-api N \
        --tailnet-port PORT --expect-build BUILD \
        --data-dir PATH
    seed_upgrade_data.py chat --base-url URL --token-file PATH \
        --manifest PATH --expect-api N

Seed fills the engine the way an owner's would be filled: a long and a
short conversation, approvals decided both ways, a finished, a stopped
and a failed run, an explicit Ask and Block in the permission policy,
goals, ideas (one manual refresh, which also reserves the daily ideas
slot), schedules (one switched off), both memory files, a paired second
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
message. The client, seed plan, ideas seed, manifest and pure
comparisons are in upgrade_client.py, upgrade_data.py,
upgrade_ideas.py, upgrade_manifest.py and upgrade_checks.py; IDENTITY.md
is in upgrade_identity.py.
"""

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_checks import (
    Check,
    build_check,
    expected_manifest,
    manifest_checks,
    report,
    report_checks,
)
from upgrade_client import ApiError, Client, connect, http_status_json
from upgrade_data import (
    CHAT_REPLY,
    REPORT_ID,
    ReportState,
    file_report,
    messages,
    pair_device,
    provider_script,
    report_state,
    seed_conversations,
    seed_schedules,
    seed_settings,
    send,
    snapshot,
    wait_run,
)
from upgrade_ideas import seed_ideas
from upgrade_identity import seed_identity, verify_identity, with_identity
from upgrade_json import JsonShapeError, optional_text, parse
from upgrade_manifest import Manifest, conversation_ids, manifest_from_json, manifest_to_json
from upgrade_runs import applied_migrations, require_seed_history, snapshot_run_history

#: The settings.json the shell writes before OLD first starts; seed
#: asserts it reached the manifest, so the settings check cannot pass
#: while comparing nothing (task 364 re-check N8).
SEEDED_SETTINGS = {"opencode_go_model": "seed-model"}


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


def check(args: argparse.Namespace) -> int:
    """The app's health verdict on the version reply: the API version the
    app expects (connect refuses another) and the app's build-match rule."""
    client = connect_args(args)
    checks = [
        Check(f"version reports api_version {client.api_version}", True, ""),
        build_check(client.version, string_option(args, "expect_build")),
    ]
    return 1 if report(checks) else 0


def seed(args: argparse.Namespace) -> int:
    client = connect_args(args)
    seed_conversations(client)
    # Before goals and memory exist, so the daily ideas job can never
    # take the day first and the manual refresh reserves it instead
    # (task 364 round 4; see upgrade_ideas.seed_ideas).
    seed_ideas(client)
    seed_settings(client)
    seed_identity(client)
    paired_token = pair_device(client)
    body = file_report(client)
    manifest = with_identity(client, snapshot(client))
    if manifest.settings_file != SEEDED_SETTINGS or manifest.settings_problem is not None:
        raise ApiError(
            f"seeded settings did not reach the manifest: {manifest.settings_file!r}, "
            f"problem {manifest.settings_problem!r}"
        )
    data_dir = Path(string_option(args, "data_dir"))
    state = report_state(data_dir)
    errors = state_errors(state)
    if errors:
        raise ApiError("; ".join(errors))
    if state.row is None:
        raise ApiError("no problem_reports row for the seed report after filing it")
    if state.screenshot_sha256 is None:
        raise ApiError("the seed report's screenshot file is missing after filing it")
    history = snapshot_run_history(client, data_dir)
    require_seed_history(history)
    manifest = replace(
        manifest,
        run_history=history,
        report_body=body,
        report_row=state.row,
        report_screenshot_sha256=state.screenshot_sha256,
    )
    write_manifest(string_option(args, "manifest"), manifest)
    token_path = Path(string_option(args, "paired_token_file"))
    token_path.write_text(paired_token)
    os.chmod(token_path, 0o600)
    print(
        f"seeded: {len(manifest.conversations)} conversations, "
        f"{sum(len(item.messages) for item in manifest.conversations)} messages, "
        f"{len(manifest.goals)} goals, {len(manifest.ideas)} ideas, "
        f"{len(manifest.devices)} devices"
    )
    return 0


def seed_schedules_command(args: argparse.Namespace) -> int:
    """Add the schedules to an already seeded engine and refresh the manifest."""
    path = string_option(args, "manifest")
    before = read_manifest(path)
    client = connect_args(args)
    seed_schedules(client)
    refreshed = replace(
        with_identity(client, snapshot(client)),
        report_body=before.report_body,
        run_history=before.run_history,
        report_row=before.report_row,
        report_screenshot_sha256=before.report_screenshot_sha256,
    )
    write_manifest(path, refreshed)
    print(f"seeded: {len(refreshed.schedules)} schedules, {len(refreshed.ideas)} ideas")
    return 0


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


def state_errors(state: ReportState) -> list[str]:
    """The stored report's read errors, row first."""
    return [error for error in (state.row_error, state.screenshot_error) if error is not None]


def report_survived(client: Client, before: Manifest) -> Check:
    """PUT the seeded report again, after the stored row and screenshot
    were compared: 200 means the intake already held it, 201 means the
    upgrade lost it and this PUT recreated it."""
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
    data_dir = Path(string_option(args, "data_dir"))
    now = with_identity(
        client, replace(snapshot(client), run_history=snapshot_run_history(client, data_dir))
    )
    checks = manifest_checks(expected_manifest(before, applied_migrations(data_dir)), now)
    checks.append(verify_identity(client, before, now))
    # The stored report row and screenshot are compared before the
    # re-PUT below can repair them. A failed read of one never skips
    # the other: the row is compared even when the screenshot cannot
    # be read, and one run names both.
    state = report_state(data_dir)
    stored = report_checks(
        before,
        state.row,
        state.screenshot_sha256,
        screenshot_read=state.screenshot_error is None,
    )
    errors = state_errors(state)
    if errors:
        stored.append(Check("problem report state readable", False, "; ".join(errors)))
    checks += stored
    checks.append(Check(f"version reports api_version {client.api_version}", True, ""))
    checks.append(build_check(client.version, string_option(args, "expect_build")))
    paired = read_text(string_option(args, "paired_token_file"))
    checks.append(paired_token_authenticates(client, paired, integer_option(args, "tailnet_port")))
    # The re-PUT runs only when the stored state matched: it would
    # rewrite a lost screenshot and destroy the evidence of the loss.
    if all(check.ok for check in stored):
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
            part.add_argument("--expect-build", required=True)
        if name in ("seed", "seed-schedules", "verify", "chat"):
            part.add_argument("--manifest", required=True)
        if name in ("seed", "verify"):
            part.add_argument("--paired-token-file", required=True)
            part.add_argument("--data-dir", required=True)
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
