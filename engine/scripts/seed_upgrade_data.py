#!/usr/bin/env python3
"""Seed a running engine with real-shaped data and verify it after an upgrade.

Task 364, part 1. The engine under test runs the scripted provider
(MAX_PROVIDER=scripted, MAX_TEST_MODE=1); ``script`` prints the provider
script each phase needs, because the script is consumed per engine start
and the new build restarts it from turn one.

    seed_upgrade_data.py script old|new
    seed_upgrade_data.py seed --base-url URL --token-file PATH \
        --manifest PATH --paired-token-file PATH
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
a message. The shared client and manifest code is in upgrade_data.py.
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_data import (
    CHAT_REPLY,
    POLICY_CHOICES,
    ApiError,
    Client,
    provider_script,
    seed_conversations,
    seed_rest,
    seed_schedules,
    send,
    snapshot,
    wait_run,
)


def seed(args: argparse.Namespace) -> int:
    client = Client(args.base_url, Path(args.token_file).read_text().strip())
    conversation_ids = seed_conversations(client)
    paired_token = seed_rest(client, args.skip_schedules)
    manifest = snapshot(client, conversation_ids)
    Path(args.manifest).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    token_path = Path(args.paired_token_file)
    token_path.write_text(paired_token)
    os.chmod(token_path, 0o600)
    counts = manifest["counts"]
    print(
        f"seeded: {counts['conversations']} conversations, {counts['messages']} messages, "
        f"{counts['goals']} goals, {counts['schedules']} schedules, "
        f"{counts['devices']} devices"
    )
    return 0


def seed_schedules_command(args: argparse.Namespace) -> int:
    """Add the schedules to an already seeded engine and refresh the manifest."""
    manifest = json.loads(Path(args.manifest).read_text())
    client = Client(args.base_url, Path(args.token_file).read_text().strip())
    seed_schedules(client)
    ids = [item["id"] for item in manifest["conversations"]]
    refreshed = snapshot(client, ids)
    Path(args.manifest).write_text(json.dumps(refreshed, indent=2, sort_keys=True) + "\n")
    print(f"seeded: {refreshed['counts']['schedules']} schedules")
    return 0


class Checks:
    def __init__(self) -> None:
        self.failures = 0

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        print(f"{'ok' if ok else 'FAIL'} - {name}" + (f" ({detail})" if detail and not ok else ""))
        self.failures += 0 if ok else 1


def verify(args: argparse.Namespace) -> int:
    manifest = json.loads(Path(args.manifest).read_text())
    client = Client(args.base_url, Path(args.token_file).read_text().strip())
    ids = [item["id"] for item in manifest["conversations"]]
    now = snapshot(client, ids)
    checks = Checks()
    checks.check(
        "conversation count", now["counts"]["conversations"] == manifest["counts"]["conversations"]
    )
    for before, after in zip(manifest["conversations"], now["conversations"], strict=True):
        checks.check(
            f"transcript {before['id'][:8]} unchanged",
            before["transcript_sha256"] == after["transcript_sha256"]
            and before["messages"] == after["messages"],
        )
    checks.check("message count", now["counts"]["messages"] == manifest["counts"]["messages"])
    checks.check("approvals unchanged", now["approvals"] == manifest["approvals"])
    checks.check(
        "explicit Ask/Block choices unchanged",
        all(now["policy"]["choices"].get(k) == v for k, v in POLICY_CHOICES.items())
        and now["policy"] == manifest["policy"],
    )
    checks.check("goals unchanged", now["goals_sha256"] == manifest["goals_sha256"])
    checks.check(
        "schedules unchanged, one switched off",
        now["schedules_sha256"] == manifest["schedules_sha256"]
        and now["schedules_enabled"] == [False, True],
    )
    checks.check("memory files unchanged", now["memory_sha256"] == manifest["memory_sha256"])
    checks.check("devices unchanged", now["devices"] == manifest["devices"])
    if args.expect_build:
        checks.check(
            "version reports the new build",
            client.version.get("engine_build") == args.expect_build,
            f"got {client.version.get('engine_build')}",
        )
    paired = Path(args.paired_token_file).read_text().strip()
    try:
        version = client.request("GET", "/v1/version", token=paired)
        paired_ok = version.get("api_version") == client.api_version
    except ApiError:
        paired_ok = False
    checks.check("paired device token still authenticates", paired_ok)
    if checks.failures:
        print(f"verify: {checks.failures} check(s) failed")
        return 1
    if args.chat:
        conversation_id = ids[1]
        run_id = send(client, conversation_id, "Seed chat after the upgrade.")
        message = wait_run(client, conversation_id, run_id, ("done", "error"))
        messages = client.request("GET", f"/v1/conversations/{conversation_id}/messages")
        reply = messages[-1]["text"] if messages else ""
        checks.check(
            "chat round completes end to end",
            message.get("run_state") == "done" and reply == CHAT_REPLY,
            f"state {message.get('run_state')}, reply {reply!r}",
        )
        if checks.failures:
            return 1
    print("verify: all checks passed")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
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
    args = parser.parse_args(argv)
    try:
        if args.command == "script":
            print(json.dumps(provider_script(args.phase)))
            return 0
        if args.command == "seed":
            return seed(args)
        if args.command == "seed-schedules":
            return seed_schedules_command(args)
        return verify(args)
    except ApiError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
