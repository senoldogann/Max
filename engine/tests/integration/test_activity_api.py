"""Integration test: the activity feed over real runs.

A chat run whose fake provider emits a tool call, a failed run and an
interrupted run (inserted running, then recovered) all show in
``GET /v1/activity`` with the right kinds.
"""

import logging
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, ToolCall
from maxd.recovery import recover_interrupted_runs
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class FakeProvider:
    """Tool call then done for "browse"; an error for anything else."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        if owner_text(messages[-1]) == "browse the news":
            yield ToolCall(id="call-1", name="browser_navigate")
            yield ToolCall(id="call-2", name="browser_navigate")
            yield Done()
        else:
            yield Error(code="transient", message="provider is down")


def _client(tmp_path: Path) -> tuple[Settings, httpx.Client]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, FakeProvider())
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client = cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )
    return settings, client


def _post_run(client: httpx.Client, text: str) -> str:
    created = client.post("/v1/conversations", json={})
    assert created.status_code == 201
    conversation_id = str(created.json()["id"])
    posted = client.post(f"/v1/conversations/{conversation_id}/messages", json={"text": text})
    assert posted.status_code == 201
    return str(posted.json()["run_id"])


def _wait_finished(settings: Settings, run_id: str) -> None:
    store = RunStore(settings.database_path)
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while time.monotonic() < deadline:
        run = store.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            return
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not finish")


def test_activity_lists_chat_failed_and_interrupted_runs(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        chat_run = _post_run(client, "browse the news")
        failed_run = _post_run(client, "do the thing")
        _wait_finished(settings, chat_run)
        _wait_finished(settings, failed_run)

        conversations = ConversationStore(settings.database_path)
        interrupted_conversation = conversations.create_conversation(None)
        conversations.add_message(interrupted_conversation.id, "user", "long task")
        run_store = RunStore(settings.database_path)
        interrupted_run = run_store.create_run(interrupted_conversation.id)
        assert recover_interrupted_runs(run_store, logging.getLogger(__name__)) == 1

        response = client.get("/v1/activity", params={"limit": 10})
        assert response.status_code == 200
        items = cast(list[JsonObject], response.json())
        by_id = {str(item["id"]): item for item in items}
        assert set(by_id) == {chat_run, failed_run, interrupted_run.id}
        assert by_id[chat_run]["kind"] == "chat"
        assert by_id[chat_run]["icon"] == "chat"
        assert by_id[chat_run]["title"] == "browse the news"
        assert by_id[chat_run]["title_kind"] == "prompt"
        assert by_id[chat_run]["detail"] == "browser_navigate"
        assert by_id[chat_run]["actions"] == ["browsed_web"]
        assert by_id[chat_run]["state"] == "finished"
        assert by_id[chat_run]["approval_summary"] is None
        assert by_id[failed_run]["kind"] == "failed"
        assert by_id[failed_run]["icon"] == "alert"
        assert by_id[failed_run]["detail"] == "provider is down"
        assert by_id[failed_run]["actions"] == []
        assert by_id[failed_run]["state"] == "failed"
        assert by_id[failed_run]["approval_summary"] is None
        assert by_id[interrupted_run.id]["kind"] == "interrupted"
        assert by_id[interrupted_run.id]["icon"] == "alert"
        assert by_id[interrupted_run.id]["title"] == "Max restarted before this finished"
        assert by_id[interrupted_run.id]["title_kind"] == "restarted"
        assert by_id[interrupted_run.id]["detail"] == "long task"
        assert by_id[interrupted_run.id]["state"] == "interrupted"
        assert by_id[interrupted_run.id]["actions"] == []
        assert by_id[interrupted_run.id]["approval_summary"] is None
        assert by_id[interrupted_run.id]["conversation_id"] == interrupted_conversation.id
        times = [str(item["time"]) for item in items]
        assert times == sorted(times, reverse=True)

        limited = client.get("/v1/activity", params={"limit": 1})
        assert limited.status_code == 200
        assert len(limited.json()) == 1


def test_activity_names_each_run_by_what_was_asked(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        created = client.post("/v1/conversations", json={})
        assert created.status_code == 201
        conversation_id = str(created.json()["id"])
        run_ids: list[str] = []
        for text in ("browse the news", "browse the weather"):
            posted = client.post(
                f"/v1/conversations/{conversation_id}/messages", json={"text": text}
            )
            assert posted.status_code == 201
            run_ids.append(str(posted.json()["run_id"]))
        for run_id in run_ids:
            _wait_finished(settings, run_id)

        response = client.get("/v1/activity", params={"limit": 10})
        assert response.status_code == 200
        items = cast(list[JsonObject], response.json())
        by_id = {str(item["id"]): item for item in items}
        assert by_id[run_ids[0]]["title"] == "browse the news"
        assert by_id[run_ids[1]]["title"] == "browse the weather"
        assert by_id[run_ids[0]]["is_main_chat"] is True
        assert by_id[run_ids[1]]["is_main_chat"] is True
        assert by_id[run_ids[0]]["conversation_title"] is None


def test_activity_requires_auth_and_a_bounded_limit(tmp_path: Path) -> None:
    _, client = _client(tmp_path)
    with client:
        assert client.get("/v1/activity").status_code == 422
        assert client.get("/v1/activity", params={"limit": 0}).status_code == 422
        assert client.get("/v1/activity", params={"limit": 201}).status_code == 422
        client.headers.pop("Authorization")
        assert client.get("/v1/activity", params={"limit": 1}).status_code == 401


def test_startup_recovery_tells_the_owner_once_in_the_activity_feed(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation(None)
    prompt = "Yarınki toplantı için sunumu hazırla ve katılımcılara gönder"
    conversations.add_message(conversation.id, "user", prompt)
    run_store = RunStore(settings.database_path)
    seeded = run_store.create_run(conversation.id)
    assert seeded.status == "running"

    # The first startup recovers the seeded run before serving.
    _, client = _client(tmp_path)
    with client:
        response = client.get("/v1/activity", params={"limit": 10})
        assert response.status_code == 200
        items = cast(list[JsonObject], response.json())
        restarted = [
            item for item in items if item["title"] == "Max restarted before this finished"
        ]
        assert len(items) == 1
        assert len(restarted) == 1
        assert restarted[0]["id"] == seeded.id
        assert restarted[0]["kind"] == "interrupted"
        assert restarted[0]["detail"] == prompt
        assert restarted[0]["conversation_id"] == conversation.id

    stored = run_store.get_run(seeded.id)
    assert stored is not None
    assert stored.status == "error"
    terminal = run_store.terminal_error(seeded.id)
    assert terminal is not None
    assert terminal.code == "interrupted"

    # A second startup finds the run terminal and adds no second row.
    _, restarted_client = _client(tmp_path)
    with restarted_client:
        response = restarted_client.get("/v1/activity", params={"limit": 10})
        assert response.status_code == 200
        items = cast(list[JsonObject], response.json())
        assert len(items) == 1
        assert items[0]["id"] == seeded.id
        assert items[0]["title"] == "Max restarted before this finished"


def test_running_rows_reach_only_an_app_that_asks_for_them(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        # Created after startup recovery, so the run stays in flight.
        conversations = ConversationStore(settings.database_path)
        conversation = conversations.create_conversation(None)
        conversations.add_message(conversation.id, "user", "Book the flight")
        running = RunStore(settings.database_path).create_run(conversation.id)
        assert running.status == "running"

        # An app that predates the state fails to decode a running row, so
        # it never gets one.
        legacy = client.get("/v1/activity", params={"limit": 10})
        assert legacy.status_code == 200
        assert legacy.json() == []

        response = client.get("/v1/activity", params={"limit": 10, "include_running": "true"})
        assert response.status_code == 200
        items = cast(list[JsonObject], response.json())
        assert [item["id"] for item in items] == [running.id]
        assert items[0]["state"] == "running"
        assert items[0]["title"] == "Book the flight"
        assert items[0]["actions"] == []
