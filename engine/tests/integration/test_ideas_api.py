"""Feed generation is a visible, tool-free run with all-or-nothing publication."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.run_launch import RunLauncher
from maxd.engine_closing import EngineClosing
from maxd.ideas.models import ChatIdea
from maxd.ideas.routine import MORNING_SUMMARY_VARIANTS, morning_summary_idea
from maxd.ideas.store import IdeaStore
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.models import GoalSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from maxd.store.goals import GoalStore, ScheduleStore
from support.waits import HANG_GUARD_SECONDS

_BATCH = [
    {"kind": "chat", "title": "Plan tea", "why": "You host tea.", "prompt": "Make a shopping list"},
    {
        "kind": "schedule",
        "title": "Check the plan",
        "why": "The week fills up quickly.",
        "prompt": "Summarize what is due",
        "cron": "0 9 * * 1",
    },
    {"kind": "chat", "title": "Çay 🫖", "why": "Senin hedefin.", "prompt": "Notları özetle"},
]


class FakeIdeas:
    def __init__(self) -> None:
        self.reply = json.dumps(_BATCH)
        self.calls: list[tuple[list[ChatMessage], str, McpConnection | None]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.calls.append((messages, system_prompt, mcp))
        yield TextDelta(self.reply)
        yield Done()


def _model_ideas(client: httpx.Client) -> list[JsonObject]:
    """The open ideas without the built-in morning summary starter, which the
    app's scheduler may offer at any tick (tests/integration/test_idea_routine.py)."""
    starters = {variant.prompt for variant in MORNING_SUMMARY_VARIANTS}
    ideas = cast(list[JsonObject], client.get("/v1/ideas").json())
    return [idea for idea in ideas if idea["prompt"] not in starters]


def _finish(client: httpx.Client, key: str, status: str) -> None:
    response = client.get(f"/v1/runs/{key}/events")
    assert response.status_code == 200
    assert f"event: {status}" in response.text


def test_refresh_validates_and_publishes_atomically(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    # Today's automatic attempt is spent before the app starts, so the startup
    # tick cannot publish the batch this test owns: past the daily hour the
    # scheduler's run would otherwise land under the refresh below.
    _ = IdeaStore(tmp_path / "ideas.json").reserve(datetime.now().astimezone().date(), False)
    fake = FakeIdeas()
    fake.reply = json.dumps([_BATCH[0] | {"emoji": "🫖"}, _BATCH[1] | {"emoji": ["👋"]}, _BATCH[2]])
    app = create_app(settings, fake)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )
    with client:
        goals = GoalStore(settings.database_path)
        _ = goals.create(GoalSpec(title="Active for the test", category="Home", status="active"))
        _ = goals.create(GoalSpec(title="Already done", category="Home", status="done"))
        _ = (tmp_path / "MEMORY.md").write_text("The owner likes tea.", encoding="utf-8")
        assert (
            client.get(
                "/v1/ideas",
                headers={"X-Max-API": str(API_VERSION), "Authorization": "Bearer invalid"},
            ).status_code
            == 401
        )
        assert _model_ideas(client) == []
        started = client.post("/v1/ideas/refresh")
        assert started.status_code == 202
        key = cast(str, started.json()["run_id"])
        _finish(client, key, "done")
        # An ideas run has its own prompt, not Max's versioned system prompt.
        assert RunStore(settings.database_path).prompt_version(key) is None
        first = _model_ideas(client)
        assert [idea["title"] for idea in first] == ["Plan tea", "Check the plan", "Çay 🫖"]
        # An idea without an emoji omits the key: a required nullable field would break
        # the stable-tag contract gate (an old engine never sends it).
        assert [idea.get("emoji") for idea in first] == ["🫖", None, None]
        assert [("emoji" in idea) for idea in first] == [True, False, False]
        assert "emoji" in fake.calls[0][1]
        assert fake.calls[0][2] is None
        assert "Active for the test" in fake.calls[0][0][0].text
        assert "Already done" not in fake.calls[0][0][0].text
        assert "The owner likes tea." in fake.calls[0][0][0].text
        activity = client.get("/v1/activity?limit=20").json()[0]
        assert activity["title"] == "Generate ideas"
        assert activity["title_kind"] == "prompt"  # Remains decodable by old apps.
        assert activity["engine_title_kind"] == "ideas"
        # Task 684: the row's outcome line is the fixed reply, so it
        # carries its copy hint and the apps localize it; the raw
        # English stays for older clients.
        assert activity["outcome"] == "Ideas are ready to review."
        assert activity["outcome_kind"] == "ideas_ready"
        # The ideas conversation is an engine chat: out of the list
        # (task 565), opened by id from its Activity row.
        assert client.get("/v1/conversations").json() == []
        row = client.get(f"/v1/conversations/{activity['conversation_id']}").json()
        assert row["id"] == activity["conversation_id"]
        assert row["title_kind"] == "ideas" and row["display_title"] == "Generate ideas"
        messages_url = f"/v1/conversations/{row['id']}/messages"
        messages = client.get(messages_url).json()
        assert [(m["text_kind"], m["text"]) for m in messages] == [
            ("ideas_prompt", "Generate ideas"),
            ("ideas_ready", "Ideas are ready to review."),
        ]
        assert row["preview_kind"] == "ideas_ready"
        assert row["preview"] == "Ideas are ready to review."
        assert "The owner likes tea." not in client.get(f"/v1/runs/{key}/events").text

        fake.reply = "BAD " + fake.reply
        bad = cast(str, client.post("/v1/ideas/refresh").json()["run_id"])
        _finish(client, bad, "error")
        assert _model_ideas(client) == first
        assert RunStore(settings.database_path).terminal_error(bad) is not None
        # The second pass reuses the same engine conversation (task 565):
        # its prompt lands after the first pass's pair, and only the
        # original pair carries copy hints.
        failed = client.get(f"/v1/conversations/{activity['conversation_id']}").json()
        assert failed["id"] == row["id"]
        failed_messages = client.get(f"/v1/conversations/{failed['id']}/messages").json()
        assert [(m.get("text_kind"), m["text"]) for m in failed_messages] == [
            ("ideas_prompt", "Generate ideas"),
            ("ideas_ready", "Ideas are ready to review."),
            (None, "Generate ideas"),
        ]
        assert failed_messages[-1]["failure"]["code"] == "malformed"

        dismiss = f"/v1/ideas/{first[0]['id']}/dismiss"
        assert client.post(dismiss).status_code == 204
        assert client.post(dismiss).status_code == 404
        assert _model_ideas(client) == first[1:]

        # The next batch proposes the dismissed idea again: it stays away.
        fake.reply = json.dumps(_BATCH)
        _finish(client, cast(str, client.post("/v1/ideas/refresh").json()["run_id"]), "done")
        assert _model_ideas(client) == first[1:]


def test_accept_dispatches_once_with_safe_permissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    settings = Settings(data_dir=tmp_path)
    fake = FakeIdeas()
    app = create_app(settings, fake)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )
    with client:
        _finish(client, cast(str, client.post("/v1/ideas/refresh").json()["run_id"]), "done")
        first, second, _ = _model_ideas(client)
        unauthorized = {"X-Max-API": str(API_VERSION), "Authorization": "Bearer invalid"}
        first_path = f"/v1/ideas/{first['id']}/accept"
        assert client.post(first_path, headers=unauthorized).status_code == 401
        accepted = client.post(first_path)
        assert accepted.status_code == 200 and accepted.json()["kind"] == "chat"
        key = cast(str, accepted.json()["run_id"])
        _finish(client, key, "done")
        run = RunStore(settings.database_path).get_run(key)
        assert run is not None and run.approval_mode == "ask_risky"
        assert run.conversation_id == accepted.json()["conversation_id"]
        messages = client.get(f"/v1/conversations/{run.conversation_id}/messages").json()
        assert messages[0]["text"] == first["prompt"]
        assert client.post(first_path).status_code == 404

        second_path = f"/v1/ideas/{second['id']}/accept"
        accepted = client.post(second_path)
        assert accepted.status_code == 200 and accepted.json()["kind"] == "schedule"
        schedule = client.get(f"/v1/schedules/{accepted.json()['schedule_id']}").json()
        assert schedule["cron"] == second["cron"]
        # The cron was asked for in the owner's zone, and is saved in it.
        assert "Time zone: Asia/Tokyo (UTC+09:00)" in fake.calls[0][1]
        assert schedule["timezone"] == "Asia/Tokyo"
        assert schedule["prompt"] == second["prompt"]
        assert schedule["enabled"] is False
        assert schedule["approval_mode"] == "ask_risky"
        assert client.post(second_path).status_code == 404
        assert len(_model_ideas(client)) == 1


def test_a_corrupt_ideas_file_ends_the_run_as_unsaved_not_malformed(
    tmp_path: Path,
) -> None:
    """Task 473 item 3, from the review of PR #338: ideas.json corrupted
    while the provider answered ended the run as ``malformed`` ("the
    provider did not return valid suggestions") although the reply was
    fine and the store was at fault."""

    class CorruptingIdeas(FakeIdeas):
        async def stream(
            self,
            messages: list[ChatMessage],
            system_prompt: str,
            mcp: McpConnection | None,
            choice: ModelChoice,
        ) -> AsyncIterator[StreamEvent]:
            _ = (tmp_path / "ideas.json").write_text("{corrupt", encoding="utf-8")
            async for event in super().stream(messages, system_prompt, mcp, choice):
                yield event

    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, CorruptingIdeas())
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        key = cast(str, client.post("/v1/ideas/refresh").json()["run_id"])
        _finish(client, key, "error")
        # The ideas chat is an engine chat (task 565): open it from Activity.
        activity = client.get("/v1/activity?limit=20").json()[0]
        conversation_id = activity["conversation_id"]
        messages = client.get(f"/v1/conversations/{conversation_id}/messages").json()
        assert messages[0]["failure"]["code"] == "transient"
        assert messages[0]["failure"]["message"] == "the result could not be saved"
        # The routes still answer 503 for the same corrupt file.
        assert client.get("/v1/ideas").status_code == 503
        assert client.post("/v1/ideas/refresh").status_code == 503


def test_refresh_with_an_unreadable_zone_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Mars/Olympus")
    settings = Settings(data_dir=tmp_path)
    fake = FakeIdeas()
    app = create_app(settings, fake)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )
    with client:
        refused = client.post("/v1/ideas/refresh")
        assert refused.status_code == 503
        assert "Mars/Olympus" in refused.json()["detail"]
    assert fake.calls == []


def test_refresh_reuses_the_inflight_job_and_stop_does_not_publish(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    class WaitingProvider:
        async def stream(
            self,
            messages: list[ChatMessage],
            system_prompt: str,
            mcp: McpConnection | None,
            choice: ModelChoice,
        ) -> AsyncIterator[StreamEvent]:
            try:
                entered.set()
                await asyncio.Future[None]()
                yield Done()
            finally:
                cancelled.set()

    app = create_app(settings, WaitingProvider())
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://max.test",
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
        ) as client:
            start = await client.post("/v1/ideas/refresh")
            assert start.status_code == 202
            await asyncio.wait_for(entered.wait(), HANG_GUARD_SECONDS)
            again = await client.post("/v1/ideas/refresh")
            assert again.json() == start.json()
            key = start.json()["run_id"]
            stopped = await client.post(f"/v1/runs/{key}/stop")
            assert stopped.status_code == 204
            assert cancelled.is_set()
            assert (await client.get("/v1/ideas")).json() == []

    asyncio.run(run())


def _on_loop() -> bool:
    try:
        _ = asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _spy(
    name: str, original: Callable[..., object], seen: list[tuple[str, bool]]
) -> Callable[..., object]:
    def spy(*args: object) -> object:
        seen.append((name, _on_loop()))
        return original(*args)

    return spy


def _failed_accept(*args: object) -> None:
    raise RuntimeError("fixture: dispatch failed")


def test_idea_routes_write_the_idea_file_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every idea-file write fsyncs; the routes run them on worker threads."""
    seen: list[tuple[str, bool]] = []
    for name in ("reserve", "take", "restore", "list_open"):
        original = cast(Callable[..., object], getattr(IdeaStore, name))
        monkeypatch.setattr(IdeaStore, name, _spy(name, original, seen))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, FakeIdeas())
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app,
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            raise_server_exceptions=False,
        ),
    )
    with client:
        _finish(client, cast(str, client.post("/v1/ideas/refresh").json()["run_id"]), "done")
        first, second, _ = _model_ideas(client)
        assert client.post(f"/v1/ideas/{first['id']}/dismiss").status_code == 204
        monkeypatch.setattr("maxd.api.ideas._accept", _failed_accept)
        assert client.post(f"/v1/ideas/{second['id']}/accept").status_code == 500
        assert second["id"] in [idea["id"] for idea in _model_ideas(client)]

    assert {name for name, _ in seen} == {"reserve", "take", "restore", "list_open"}
    assert [entry for entry in seen if entry[1]] == []


def _client(tmp_path: Path) -> tuple[Settings, httpx.Client]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, FakeIdeas())
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app,
            headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            raise_server_exceptions=False,
        ),
    )
    return settings, client


def test_a_failed_builtin_accept_restores_it_not_dismissed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 518 (M62): take retired the morning starter's key and a failed
    accept restored it open and dismissed at once."""
    _settings, client = _client(tmp_path)
    store = IdeaStore(tmp_path / "ideas.json")
    store.add([morning_summary_idea("en-US")], datetime(2026, 12, 13, 9, tzinfo=UTC), "Etc/UTC")
    idea = store.list_open()[0]

    def refuse(*args: object) -> None:
        raise RuntimeError("fixture: schedule store unavailable")

    monkeypatch.setattr(ScheduleStore, "create", refuse)
    with client:
        assert client.post(f"/v1/ideas/{idea.id}/accept").status_code == 500
    assert [open_idea.id for open_idea in store.list_open()] == [idea.id]
    stored = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))
    assert stored["dismissed"] == []


def test_a_failed_chat_accept_leaves_no_empty_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 518 (M62): the chat was created before the run was refused,
    leaving an empty conversation titled with the idea."""
    settings, client = _client(tmp_path)
    store = IdeaStore(tmp_path / "ideas.json")
    store.add(
        [ChatIdea(kind="chat", title="Plan tea", why="You host tea.", prompt="List it")],
        datetime(2026, 12, 13, 9, tzinfo=UTC),
        "Etc/UTC",
    )
    idea = store.list_open()[0]

    def closing(self: RunLauncher) -> None:
        raise EngineClosing

    monkeypatch.setattr(RunLauncher, "refuse_when_closing", closing)
    with client:
        assert client.post(f"/v1/ideas/{idea.id}/accept").status_code == 503
    assert idea.id in [open_idea.id for open_idea in store.list_open()]
    with sqlite3.connect(settings.database_path) as db:
        titles = [row[0] for row in db.execute("SELECT title FROM conversations")]
    assert "Plan tea" not in titles
