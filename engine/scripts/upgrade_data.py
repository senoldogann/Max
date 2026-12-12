"""Seed plan and snapshot for the upgrade test (task 364).

Standard library only, public HTTP API only (see upgrade_client.py). Used
by seed_upgrade_data.py.
"""

import base64
import time

from upgrade_client import TIMEOUT_SECONDS, ApiError, Client, http_json
from upgrade_json import (
    Json,
    JsonObject,
    as_object,
    field,
    flag,
    integer,
    objects,
    optional_text,
    text,
)
from upgrade_manifest import (
    ConversationDigest,
    Counts,
    Device,
    Manifest,
    Policy,
    canonical_hash,
    digest_by_id,
    transcript,
)

LONG_TURNS = 12
SHORT_TURNS = 2
REPORT_ID = "00000000-0000-4000-8000-000000000364"
CHAT_REPLY = "Seed reply after the upgrade."
POLICY_CHOICES = {"web_browsing": "ask", "payment": "block"}
APPROVAL_STATUSES = ("allowed", "denied", "pending", "expired")
MEMORY_FILES = ("soul", "memory")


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
        turns.append([{"type": "text", "text": f"Seed long reply {index}."}])
    for index in range(SHORT_TURNS):
        turns.append([{"type": "text", "text": f"Seed short reply {index}."}])
    turns.append(_approval_turn())
    turns.append(_approval_turn())
    turns.append([{"type": "error", "code": "transient", "message": "Seed failure."}])
    turns.append(
        [
            {"type": "text", "text": "Seed reply before the stop."},
            {"type": "wait", "milliseconds": 30000},
        ]
    )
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
    wait_run(client, stopped, run_id, ("running",))
    client.post(f"/v1/runs/{run_id}/stop", {})
    wait_run(client, stopped, run_id, ("done", "error"))
    ids.append(stopped)
    return ids


def seed_schedules(client: Client) -> None:
    """The two seed schedules. A scripted engine refuses to store any
    schedule, so upgrade-smoke seeds these in a separate start of the old
    build under its real provider name; nothing fires (yearly, and one
    switched off) and no provider is called."""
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
    """Pair a second device and allow it; returns its token."""
    code = text(as_object(client.post("/v1/pairing", {})), "code")
    exchanged = as_object(
        http_exchange(client, {"code": code, "device_name": "Seed second device"})
    )
    client.post(f"/v1/pairing/pending/{integer(exchanged, 'device_id')}/decision", {"allow": True})
    return text(exchanged, "token")


def http_exchange(client: Client, body: JsonObject) -> Json:
    """The pairing exchange: the new device has no token yet."""
    headers = {"X-Max-API": str(client.api_version)}
    return http_json("POST", client.base_url + "/v1/pairing/exchange", body, headers)


def file_report(client: Client) -> None:
    client.request(
        "PUT",
        f"/v1/reports/{REPORT_ID}",
        {
            "id": REPORT_ID,
            "created_at": "2026-01-01T00:00:00Z",
            "note": "Seed problem report for the upgrade test.",
            "platform": "macos",
            "app_version": "0.0.0-seed",
            "app_build": "seed",
            "os_version": "seed",
            "device_model": "seed",
            "api_version": client.api_version,
            "connection": "live",
            "screen": "seed",
            "events": [],
            "previous_session_events": [],
            "screenshot_jpeg": base64.b64encode(b"\xff\xd8\xff\xe0seed").decode(),
        },
        {},
    )


def snapshot(client: Client, conversation_ids: list[str]) -> Manifest:
    conversations: list[ConversationDigest] = []
    for conversation_id in conversation_ids:
        rows = messages(client, conversation_id)
        conversations.append(
            ConversationDigest(conversation_id, len(rows), canonical_hash(transcript(rows)))
        )
    approvals = {
        status: sorted(
            text(item, "id")
            for item in objects(client.get(f"/v1/approvals?status={status}&limit=100"))
        )
        for status in APPROVAL_STATUSES
    }
    policy = as_object(client.get("/v1/policy"))
    goals = objects(client.get("/v1/goals"))
    schedules = objects(client.get("/v1/schedules"))
    devices = objects(client.get("/v1/devices"))
    return Manifest(
        version=client.version,
        conversations=conversations,
        counts=Counts(
            conversations=len(conversations),
            messages=sum(item.messages for item in conversations),
            goals=len(goals),
            schedules=len(schedules),
            devices=len(devices),
        ),
        approvals=approvals,
        policy=Policy(
            revision=integer(policy, "revision"),
            choices={
                text(row, "id"): text(row, "choice") for row in objects(field(policy, "categories"))
            },
        ),
        goals_sha256=digest_by_id(goals, ("id", "title", "category", "status", "progress_note")),
        schedules_sha256=digest_by_id(
            schedules, ("id", "prompt", "kind", "cron", "timezone", "enabled")
        ),
        schedules_enabled=sorted(flag(schedule, "enabled") for schedule in schedules),
        memory_sha256={
            name: text(as_object(client.get(f"/v1/memory/{name}")), "sha256")
            for name in MEMORY_FILES
        },
        devices=sorted(
            (Device(integer(row, "id"), text(row, "name"), text(row, "kind")) for row in devices),
            key=lambda device: device.id,
        ),
        report_id=REPORT_ID,
        attachments="not seeded: no attachment API yet (task 248)",
    )
