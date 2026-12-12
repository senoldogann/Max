"""Shared client, seed plan and manifest snapshot for the upgrade test.

Task 364. Standard library only, public HTTP API only: this runs against
the OLD build, so it imports nothing from maxd and speaks the API version
the engine itself reports. Used by seed_upgrade_data.py.
"""

import base64
import hashlib
import json
import time
import urllib.error
import urllib.request

LONG_TURNS = 12
SHORT_TURNS = 2
REPORT_ID = "00000000-0000-4000-8000-000000000364"
CHAT_REPLY = "Seed reply after the upgrade."
POLICY_CHOICES = {"web_browsing": "ask", "payment": "block"}
TIMEOUT_SECONDS = 30.0


def provider_script(phase: str) -> dict:
    """The scripted-provider turns one phase consumes, in order."""
    if phase == "new":
        return {"turns": [[{"type": "text", "text": CHAT_REPLY}]]}
    turns: list[list[dict]] = []
    for index in range(LONG_TURNS):
        turns.append([{"type": "text", "text": f"Seed long reply {index}."}])
    for index in range(SHORT_TURNS):
        turns.append([{"type": "text", "text": f"Seed short reply {index}."}])
    turns.append(
        [
            {
                "type": "approval",
                "label": "Send reply",
                "allowed_text": "Seed approval was allowed.",
                "denied_text": "Seed approval was denied.",
            }
        ]
    )
    turns.append(
        [
            {
                "type": "approval",
                "label": "Send reply",
                "allowed_text": "Seed approval was allowed.",
                "denied_text": "Seed approval was denied.",
            }
        ]
    )
    turns.append([{"type": "error", "code": "transient", "message": "Seed failure."}])
    turns.append(
        [
            {"type": "text", "text": "Seed reply before the stop."},
            {"type": "wait", "milliseconds": 30000},
        ]
    )
    return {"turns": turns}


class ApiError(RuntimeError):
    pass


class Client:
    """One engine over HTTP, speaking the API version it reports."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        version = self.request("GET", "/v1/version")
        self.api_version = version["api_version"]
        self.version = version

    def request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str | None = None,
        anonymous: bool = False,
        headers: dict | None = None,
    ) -> dict | list:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if not anonymous:
            request.add_header("Authorization", f"Bearer {token or self.token}")
        if hasattr(self, "api_version"):
            request.add_header("X-Max-API", str(self.api_version))
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:300]
            raise ApiError(f"{method} {path} -> {error.code}: {detail}") from None
        return json.loads(raw) if raw else {}


def canonical_hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def transcript(messages: list[dict]) -> list[dict]:
    return [
        {
            "role": message["role"],
            "text": message["text"],
            "run_state": message.get("run_state"),
            "failure": (message.get("failure") or {}).get("code"),
        }
        for message in messages
    ]


def wait_run(client: Client, conversation_id: str, run_id: str, states: tuple[str, ...]) -> dict:
    """Poll the conversation until the run's message reaches a wanted state."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        messages = client.request("GET", f"/v1/conversations/{conversation_id}/messages")
        for message in messages:
            if message.get("run_id") == run_id and message.get("run_state") in states:
                return message
        time.sleep(0.1)
    raise ApiError(f"run {run_id} did not reach {states} in time")


def send(client: Client, conversation_id: str, text: str) -> str:
    created = client.request(
        "POST", f"/v1/conversations/{conversation_id}/messages", {"text": text}
    )
    return created["run_id"]


def converse(client: Client, title: str, texts: list[str]) -> str:
    conversation = client.request("POST", "/v1/conversations", {"title": title})
    for text in texts:
        run_id = send(client, conversation["id"], text)
        wait_run(client, conversation["id"], run_id, ("done",))
    return conversation["id"]


def decide_approval(client: Client, conversation_id: str, text: str, allow: bool) -> None:
    run_id = send(client, conversation_id, text)
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        pending = client.request("GET", "/v1/approvals?status=pending&limit=100")
        mine = [item for item in pending if item["run_id"] == run_id]
        if mine:
            client.request("POST", f"/v1/approvals/{mine[0]['id']}/decision", {"allow": allow})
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
    approvals = client.request("POST", "/v1/conversations", {"title": "Seed approvals"})
    # A new conversation defaults to Full Auto, which would decide the
    # scripted approvals itself and leave no card to decide.
    client.request("PATCH", f"/v1/conversations/{approvals['id']}", {"approval_mode": "ask_risky"})
    decide_approval(client, approvals["id"], "Seed approval allowed?", True)
    decide_approval(client, approvals["id"], "Seed approval denied?", False)
    ids.append(approvals["id"])
    failed = client.request("POST", "/v1/conversations", {"title": "Seed failed run"})
    run_id = send(client, failed["id"], "Seed failure please.")
    wait_run(client, failed["id"], run_id, ("error",))
    ids.append(failed["id"])
    stopped = client.request("POST", "/v1/conversations", {"title": "Seed stopped run"})
    run_id = send(client, stopped["id"], "Seed stop please.")
    wait_run(client, stopped["id"], run_id, ("running",))
    client.request("POST", f"/v1/runs/{run_id}/stop", {})
    wait_run(client, stopped["id"], run_id, ("done", "error"))
    ids.append(stopped["id"])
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
        client.request(
            "POST",
            "/v1/schedules",
            {
                "prompt": prompt,
                "kind": "cron",
                "cron": cron,
                "timezone": "Europe/Helsinki",
                "enabled": enabled,
            },
        )


def seed_rest(client: Client, skip_schedules: bool) -> str:
    """Policy, goals, schedules, memory, pairing and the report; the paired token."""
    for category, choice in POLICY_CHOICES.items():
        revision = client.request("GET", "/v1/policy")["revision"]
        client.request(
            "PATCH",
            f"/v1/policy/categories/{category}",
            {"choice": choice},
            headers={"If-Match": f'"{revision}"'},
        )
    client.request(
        "POST",
        "/v1/goals",
        {
            "title": "Seed goal one",
            "category": "seed",
            "status": "active",
            "progress_note": "Seed progress.",
        },
    )
    client.request(
        "POST",
        "/v1/goals",
        {"title": "Seed goal two", "category": "seed", "status": "done"},
    )
    if not skip_schedules:
        seed_schedules(client)
    for name in ("soul", "memory"):
        current = client.request("GET", f"/v1/memory/{name}")
        client.request(
            "PUT",
            f"/v1/memory/{name}",
            {
                "content": f"# Seed {name}\n\nSeed {name} content for the upgrade test.\n",
                "base_sha256": current["sha256"],
            },
        )
    code = client.request("POST", "/v1/pairing", {})
    exchanged = client.request(
        "POST",
        "/v1/pairing/exchange",
        {"code": code["code"], "device_name": "Seed second device"},
        anonymous=True,
    )
    client.request(
        "POST",
        f"/v1/pairing/pending/{exchanged['device_id']}/decision",
        {"allow": True},
    )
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
    )
    return exchanged["token"]


def snapshot(client: Client, conversation_ids: list[str]) -> dict:
    conversations = []
    for conversation_id in conversation_ids:
        messages = client.request("GET", f"/v1/conversations/{conversation_id}/messages")
        conversations.append(
            {
                "id": conversation_id,
                "messages": len(messages),
                "transcript_sha256": canonical_hash(transcript(messages)),
            }
        )
    approvals = {}
    for status in ("allowed", "denied", "pending", "expired"):
        found = client.request("GET", f"/v1/approvals?status={status}&limit=100")
        approvals[status] = sorted(item["id"] for item in found)
    policy = client.request("GET", "/v1/policy")
    goals = client.request("GET", "/v1/goals")
    schedules = client.request("GET", "/v1/schedules")
    devices = client.request("GET", "/v1/devices")
    memory = {
        name: client.request("GET", f"/v1/memory/{name}")["sha256"] for name in ("soul", "memory")
    }
    return {
        "version": client.version,
        "conversations": conversations,
        "counts": {
            "conversations": len(conversations),
            "messages": sum(item["messages"] for item in conversations),
            "goals": len(goals),
            "schedules": len(schedules),
            "devices": len(devices),
        },
        "approvals": approvals,
        "policy": {
            "revision": policy["revision"],
            "choices": {row["id"]: row["choice"] for row in policy["categories"]},
        },
        "goals_sha256": canonical_hash(
            sorted(
                (
                    {
                        key: goal[key]
                        for key in ("id", "title", "category", "status", "progress_note")
                    }
                    for goal in goals
                ),
                key=lambda goal: goal["id"],
            )
        ),
        "schedules_sha256": canonical_hash(
            sorted(
                (
                    {
                        key: schedule[key]
                        for key in ("id", "prompt", "kind", "cron", "timezone", "enabled")
                    }
                    for schedule in schedules
                ),
                key=lambda schedule: schedule["id"],
            )
        ),
        "schedules_enabled": sorted(schedule["enabled"] for schedule in schedules),
        "memory_sha256": memory,
        "devices": sorted(
            (
                {"id": device["id"], "name": device["name"], "kind": device["kind"]}
                for device in devices
            ),
            key=lambda device: device["id"],
        ),
        "report_id": REPORT_ID,
        "attachments": "not seeded: no attachment API yet (task 248)",
    }
