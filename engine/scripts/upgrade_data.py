"""Seed plan and snapshot for the upgrade test (task 364).

Standard library only (see upgrade_client.py). The snapshot reads the
public HTTP API; the one exception is the problem report's stored row
and screenshot file, read from the data directory because the intake
is write-only and a re-PUT would repair a lost screenshot.
"""

import base64
import hashlib
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from upgrade_client import TIMEOUT_SECONDS, ApiError, Client, http_json
from upgrade_ideas import ideas_turn
from upgrade_json import (
    Json,
    JsonObject,
    as_object,
    field,
    integer,
    objects,
    optional_object,
    optional_text,
    text,
)
from upgrade_manifest import SKIPS, Conversation, Manifest, Policy
from upgrade_runs import empty_history, wait_for_scripted_text

LONG_TURNS = 12
SHORT_TURNS = 2
REPORT_ID = "00000000-0000-4000-8000-000000000364"
CHAT_REPLY = "Seed reply after the upgrade."
POLICY_CHOICES = {"web_browsing": "ask", "payment": "block"}
APPROVAL_STATUSES = ("allowed", "denied", "pending", "expired")
MEMORY_FILES = ("soul", "memory")

# Fields left out of the snapshot, each with its reason.
# A device's last_seen_at is in-memory; current names the caller.
DEVICE_IGNORE = ("last_seen_at", "current")
# A schedule's blocked is derived from the running provider, and the
# seed and verify phases run different providers on purpose.
SCHEDULE_IGNORE = ("blocked",)


def _approval_turn() -> list[Json]:
    return [
        {
            "type": "approval",
            "label": "Send reply",
            "allowed_text": "Seed approval was allowed.",
            "denied_text": "Seed approval was denied.",
        }
    ]


def provider_script(phase: str) -> JsonObject:
    """The scripted-provider turns one phase consumes, in order."""
    if phase == "new":
        return {"turns": [[{"type": "text", "text": CHAT_REPLY}]]}
    turns: list[Json] = []
    for index in range(LONG_TURNS):
        turn: list[Json] = [{"type": "text", "text": f"Seed long reply {index}."}]
        if index == 0:
            # The oldest stable scripted provider can emit a tool call but not a result.
            turn.insert(0, {"type": "tool_call", "name": "web_search", "id": "seed-step"})
        turns.append(turn)
    for index in range(SHORT_TURNS):
        turns.append([{"type": "text", "text": f"Seed short reply {index}."}])
    turns += [_approval_turn(), _approval_turn()]
    turns.append([{"type": "error", "code": "transient", "message": "Seed failure."}])
    turns.append(
        [
            {"type": "text", "text": "Seed reply before the stop."},
            {"type": "wait", "milliseconds": 30000},
        ]
    )
    # seed() refreshes the ideas after every conversation, so that
    # refresh consumes the last turn.
    turns.append(ideas_turn())
    return {"turns": turns}


def messages(client: Client, conversation_id: str) -> list[JsonObject]:
    return objects(client.get(f"/v1/conversations/{conversation_id}/messages"))


def wait_run(
    client: Client, conversation_id: str, run_id: str, states: tuple[str, ...]
) -> JsonObject:
    """Poll the conversation until the run's message reaches a wanted state."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        for message in messages(client, conversation_id):
            if (
                optional_text(message, "run_id") == run_id
                and optional_text(message, "run_state") in states
            ):
                return message
        time.sleep(0.1)
    raise ApiError(f"run {run_id} in conversation {conversation_id} did not reach {states}")


def send(client: Client, conversation_id: str, message: str) -> str:
    created = client.post(f"/v1/conversations/{conversation_id}/messages", {"text": message})
    return text(as_object(created), "run_id")


def create_conversation(client: Client, title: str) -> str:
    return text(as_object(client.post("/v1/conversations", {"title": title})), "id")


def converse(client: Client, title: str, questions: list[str]) -> str:
    conversation_id = create_conversation(client, title)
    for question in questions:
        run_id = send(client, conversation_id, question)
        wait_run(client, conversation_id, run_id, ("done",))
    return conversation_id


def decide_approval(client: Client, conversation_id: str, question: str, allow: bool) -> None:
    run_id = send(client, conversation_id, question)
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        pending = objects(client.get("/v1/approvals?status=pending&limit=100"))
        mine = [item for item in pending if text(item, "run_id") == run_id]
        if mine:
            client.post(f"/v1/approvals/{text(mine[0], 'id')}/decision", {"allow": allow})
            wait_run(client, conversation_id, run_id, ("done",))
            return
        time.sleep(0.1)
    raise ApiError(f"no approval appeared for run {run_id}")


def seed_conversations(client: Client) -> list[str]:
    ids = [
        converse(
            client,
            "Seed long conversation",
            [f"Seed long question {index}." for index in range(LONG_TURNS)],
        ),
        converse(
            client,
            "Seed short conversation",
            [f"Seed short question {index}." for index in range(SHORT_TURNS)],
        ),
    ]
    approvals = create_conversation(client, "Seed approvals")
    # A new conversation defaults to Full Auto, which would decide the
    # scripted approvals itself and leave no card to decide.
    client.request("PATCH", f"/v1/conversations/{approvals}", {"approval_mode": "ask_risky"}, {})
    decide_approval(client, approvals, "Seed approval allowed?", True)
    decide_approval(client, approvals, "Seed approval denied?", False)
    ids.append(approvals)
    failed = create_conversation(client, "Seed failed run")
    wait_run(client, failed, send(client, failed, "Seed failure please."), ("error",))
    ids.append(failed)
    stopped = create_conversation(client, "Seed stopped run")
    run_id = send(client, stopped, "Seed stop please.")
    wait_for_scripted_text(client, run_id)
    wait_run(client, stopped, run_id, ("running",))
    client.post(f"/v1/runs/{run_id}/stop", {})
    wait_run(client, stopped, run_id, ("done", "error"))
    ids.append(stopped)
    return ids


def seed_schedules(client: Client) -> None:
    """The two seed schedules. A scripted engine refuses to store any
    schedule, so upgrade-smoke seeds these in a separate start of the
    old build under its real provider name. The schedules do not fire
    (yearly, and one switched off), and that start's daily ideas job
    finds today's slot already taken by seed_ideas, so it adds no idea
    the manifest does not hold.
    """
    for prompt, cron, enabled in (
        ("Seed yearly schedule.", "0 9 1 1 *", True),
        ("Seed switched-off schedule.", "0 9 * * *", False),
    ):
        client.post(
            "/v1/schedules",
            {
                "prompt": prompt,
                "kind": "cron",
                "cron": cron,
                "timezone": "Europe/Helsinki",
                "enabled": enabled,
            },
        )


def seed_settings(client: Client) -> None:
    """Explicit Ask and Block policy choices, two goals and both memory files."""
    for category, choice in POLICY_CHOICES.items():
        revision = integer(as_object(client.get("/v1/policy")), "revision")
        client.request(
            "PATCH",
            f"/v1/policy/categories/{category}",
            {"choice": choice},
            {"If-Match": f'"{revision}"'},
        )
    client.post(
        "/v1/goals",
        {
            "title": "Seed goal one",
            "category": "seed",
            "status": "active",
            "progress_note": "Seed progress.",
        },
    )
    client.post("/v1/goals", {"title": "Seed goal two", "category": "seed", "status": "done"})
    for name in MEMORY_FILES:
        current = as_object(client.get(f"/v1/memory/{name}"))
        client.request(
            "PUT",
            f"/v1/memory/{name}",
            {
                "content": f"# Seed {name}\n\nSeed {name} content for the upgrade test.\n",
                "base_sha256": text(current, "sha256"),
            },
            {},
        )


def pair_device(client: Client) -> str:
    """Pair a second device and allow it; returns its token.

    The token is read first and the rest parsed without it, so a shape
    error about the exchange reply can never print the token.
    """
    code = text(as_object(client.post("/v1/pairing", {})), "code")
    exchanged = as_object(
        http_exchange(client, {"code": code, "device_name": "Seed second device"})
    )
    token = text(exchanged, "token")
    rest = {key: value for key, value in exchanged.items() if key != "token"}
    client.post(f"/v1/pairing/pending/{integer(rest, 'device_id')}/decision", {"allow": True})
    return token


def http_exchange(client: Client, body: JsonObject) -> Json:
    """The pairing exchange: the new device has no token yet."""
    headers = {"X-Max-API": str(client.api_version)}
    return http_json("POST", client.base_url + "/v1/pairing/exchange", body, headers)


def report_body(api_version: int) -> JsonObject:
    return {
        "id": REPORT_ID,
        "created_at": "2026-01-01T00:00:00Z",
        "note": "Seed problem report for the upgrade test.",
        "platform": "macos",
        "app_version": "0.0.0-seed",
        "app_build": "seed",
        "os_version": "seed",
        "device_model": "seed",
        "api_version": api_version,
        "connection": "live",
        "screen": "seed",
        "events": [],
        "previous_session_events": [],
        "screenshot_jpeg": base64.b64encode(b"\xff\xd8\xff\xe0seed").decode(),
    }


def file_report(client: Client) -> JsonObject:
    """File the seed report; returns the exact body, which verify PUTs
    again: the write-only intake answers 200 for a report it already
    holds and 201 for one it had to create, so survival is checkable."""
    body = report_body(client.api_version)
    client.request("PUT", f"/v1/reports/{REPORT_ID}", body, {})
    return body


def _without(row: JsonObject, ignored: tuple[str, ...]) -> JsonObject:
    return {key: value for key, value in row.items() if key not in ignored}


def _settled_conversations(client: Client) -> list[Conversation]:
    """Every conversation with its messages, once no run is still going.

    A start under the real provider name runs the ideas job, which adds
    a conversation whose run settles on its own schedule; a snapshot
    taken mid-run would turn verify red later for timing, not data
    loss. Bounded: a run that never settles is
    an error naming it, not a hang.
    """
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while True:
        conversations = [
            Conversation(row=row, messages=messages(client, text(row, "id")))
            for row in objects(client.get("/v1/conversations"))
        ]
        running = [
            text(item.row, "id")
            for item in conversations
            for message in item.messages
            if optional_text(message, "run_state") in ("queued", "running")
        ]
        if not running:
            return conversations
        if time.monotonic() >= deadline:
            raise ApiError(f"runs in conversations {running} did not settle before the snapshot")
        time.sleep(0.25)


def snapshot(client: Client) -> Manifest:
    """Snapshot API rows whole; settings compare file values, not the environment."""
    conversations = _settled_conversations(client)
    approvals = [
        row
        for status in APPROVAL_STATUSES
        for row in objects(client.get(f"/v1/approvals?status={status}&limit=100"))
    ]
    policy = as_object(client.get("/v1/policy"))
    settings = as_object(client.get("/v1/settings"))
    values = as_object(field(settings, "values"))
    sources = as_object(field(settings, "sources"))
    problem = optional_object(settings, "file_problem")
    return Manifest(
        engine_version=client.version,
        conversations=conversations,
        approvals=approvals,
        policy=Policy(
            revision=integer(policy, "revision"),
            choices={
                text(row, "id"): text(row, "choice") for row in objects(field(policy, "categories"))
            },
            never_ask=policy.get("never_ask") is True,
        ),
        goals=objects(client.get("/v1/goals")),
        ideas=objects(client.get("/v1/ideas")),
        schedules=[_without(row, SCHEDULE_IGNORE) for row in objects(client.get("/v1/schedules"))],
        devices=[_without(row, DEVICE_IGNORE) for row in objects(client.get("/v1/devices"))],
        settings_file={key: value for key, value in values.items() if sources.get(key) == "file"},
        settings_problem=None if problem is None else optional_text(problem, "reason"),
        memory_sha256={
            name: text(as_object(client.get(f"/v1/memory/{name}")), "sha256")
            for name in MEMORY_FILES
        },
        report_body=None,
        report_row=None,
        report_screenshot_sha256=None,
        skips=list(SKIPS),
        run_history=empty_history(),
    )


class ReportState(NamedTuple):
    """Row and screenshot digest, each with its own read error, so one
    failed read never hides the other's result or invents a line."""

    row: JsonObject | None
    screenshot_sha256: str | None
    row_error: str | None = None
    screenshot_error: str | None = None


def _screenshot_digest(screenshot: Path) -> tuple[str | None, str | None]:
    """The file's sha256, or None when it is gone; any other read
    failure is an error, never "missing", so it is not mistaken for
    a lost file."""
    try:
        return hashlib.sha256(screenshot.read_bytes()).hexdigest(), None
    except FileNotFoundError:
        return None, None
    except OSError as error:
        return None, f"reading the seed report's screenshot {screenshot}: {error}"


def report_state(data_dir: Path) -> ReportState:
    """The seeded report's stored row and its screenshot file's sha256.

    Read from the data directory, not the API: the intake is write-only
    and a re-PUT rewrites a lost screenshot, so only the stored row and
    file prove the upgrade kept them. Row and file are read
    independently, so a lost screenshot never hides a rewritten row, or
    the other way round. Every column is read, so a column the new
    engine adds shows up as a new field. The database opens read-only,
    so a missing one is an error, not an empty file the read created.
    """
    digest, screenshot_error = _screenshot_digest(data_dir / "reports" / f"{REPORT_ID}.jpg")
    database = (data_dir / "maxd.sqlite3").absolute().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(database, uri=True)) as connection:
            cursor = connection.execute("SELECT * FROM problem_reports WHERE id = ?", (REPORT_ID,))
            row = cursor.fetchone()
            names = [column[0] for column in cursor.description]
    except sqlite3.Error as error:
        row_error = f"reading the seed report's row in {data_dir}: {error}"
        return ReportState(None, digest, row_error, screenshot_error)
    stored = None if row is None else dict(zip(names, row, strict=True))
    return ReportState(stored, digest, None, screenshot_error)
