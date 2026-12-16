"""The paired chat API admits messages durably before running them in order."""

import asyncio
import sqlite3
import threading
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pytest import MonkeyPatch

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.message_routes import register_message_route
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import MIGRATIONS, ConversationStore, DeviceTokenStore, Message, RunStore, connect
from maxd.store.attachments import AttachmentStore
from support.run_resume import wait_idle
from support.run_stop import entered, stop_launcher, stop_limits, stop_settings
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class HeldReply:
    def __init__(self, fail_first: bool = False) -> None:
        self.fail_first = fail_first
        self.first_started = asyncio.Event()
        self.finish_first = asyncio.Event()
        self.histories: list[list[str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        if owner_text(messages[-1]) == "first":
            self.first_started.set()
            await self.finish_first.wait()
            if self.fail_first:
                yield Error("quota", "test quota")
                return
        yield TextDelta(f"reply to {owner_text(messages[-1])}")
        yield Done()


def test_two_devices_send_into_one_ordered_chat(tmp_path: Path) -> None:
    asyncio.run(_two_devices_send_into_one_ordered_chat(tmp_path))


async def _two_devices_send_into_one_ordered_chat(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = HeldReply()
    app = create_app(settings, provider)
    devices = DeviceTokenStore(settings.database_path)
    mac = {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {devices.create_device_token('Mac')}",
    }
    phone = {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {devices.create_device_token('iPhone')}",
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=mac, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=mac, json={"text": "first"})
        assert first.status_code == 201
        await asyncio.wait_for(provider.first_started.wait(), HANG_GUARD_SECONDS)
        second = await client.post(path, headers=phone, json={"text": "second"})
        third = await client.post(path, headers=mac, json={"text": "third"})
        assert second.status_code == third.status_code == 201
        run_id = str(second.json()["run_id"])
        version = await client.get("/v1/version", headers=phone)
        assert version.json()["chat_queue"] is True
        active = await client.get("/v1/runs/active", headers=phone)
        assert [row["status"] for row in active.json()] == ["running", "queued", "queued"]
        waiting = (await client.get(path, headers=phone)).json()
        assert [row["run_state"] for row in waiting] == ["running", "queued", "queued"]
        queued = RunStore(settings.database_path).get_run(run_id)
        assert queued is not None
        assert queued.status == "queued"

        provider.finish_first.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            events = await client.get(f"/v1/runs/{third.json()['run_id']}/events", headers=phone)
        assert events.status_code == 200
        assert provider.histories == [
            ["first"],
            ["first", "reply to first", "second"],
            ["first", "reply to first", "second", "reply to second", "third"],
        ]
        history = await client.get(path, headers=phone)
        assert [item["text"] for item in history.json()] == [
            "first",
            "reply to first",
            "second",
            "reply to second",
            "third",
            "reply to third",
        ]


def test_restart_interrupts_only_the_started_message(tmp_path: Path) -> None:
    asyncio.run(_restart_interrupts_only_the_started_message(tmp_path))


async def _restart_interrupts_only_the_started_message(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldReply()
    app = create_app(settings, held)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), HANG_GUARD_SECONDS)
        second = await client.post(path, headers=headers, json={"text": "second"})
        assert first.status_code == second.status_code == 201
    restarted_provider = HeldReply()
    restarted = create_app(settings, restarted_provider)
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restarted), base_url="http://test"
        ) as client,
    ):
        endpoint = f"/v1/runs/{second.json()['run_id']}/events"
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            events = await client.get(endpoint, params={"include_started": "true"}, headers=headers)
            old_events = await client.get(endpoint, headers=headers)
        assert events.status_code == old_events.status_code == 200
        assert "event: started" in events.text and "event: started" not in old_events.text
        assert restarted_provider.histories == [["first", "second"]]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "second", "reply to second"]
        assert history[0]["failure"]["error_detail"]["kind"] == "engine_restarted"
        assert history[1]["failure"] is None


def test_stopping_all_does_not_dispatch_waiting_messages(tmp_path: Path) -> None:
    asyncio.run(_stopping_all_does_not_dispatch_waiting_messages(tmp_path))


async def _stopping_all_does_not_dispatch_waiting_messages(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldReply()
    app = create_app(settings, held)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), HANG_GUARD_SECONDS)
        message = {"text": "paused", "message_id": "425d4210-ec49-4394-b701-61e1903e70af"}
        second = await client.post(path, headers=headers, json=message)
        duplicate = await client.post(path, headers=headers, json=message)
        conflicting = await client.post(
            path, headers=headers, json={**message, "text": "different"}
        )
        assert first.status_code == second.status_code == duplicate.status_code == 201
        by_id = f"{path}/{message['message_id']}"
        replay = await client.put(by_id, headers=headers, json={"text": message["text"]})
        changed = await client.put(by_id, headers=headers, json={"text": "not the same"})
        assert second.json() == duplicate.json() == replay.json()
        assert conflicting.status_code == changed.status_code == 409
        stopped = await client.post("/v1/runs/stop", headers=headers)
        assert stopped.status_code == 200
        assert stopped.json()["stopped"] == [first.json()["run_id"], second.json()["run_id"]]
        third = await client.post(path, headers=headers, json={"text": "next conversation turn"})
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{third.json()['run_id']}/events", headers=headers)
        # The stopped, never-started prompt is not instructions for the next run.
        assert held.histories == [["first"], ["first", "next conversation turn"]]


def test_failure_belongs_to_first_message_and_second_still_runs(tmp_path: Path) -> None:
    asyncio.run(_failure_belongs_to_first_message_and_second_still_runs(tmp_path))


async def _failure_belongs_to_first_message_and_second_still_runs(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldReply(fail_first=True)
    app = create_app(settings, held)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), HANG_GUARD_SECONDS)
        second = await client.post(path, headers=headers, json={"text": "second"})
        assert first.status_code == second.status_code == 201
        held.finish_first.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{second.json()['run_id']}/events", headers=headers)
        messages = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in messages] == ["first", "second", "reply to second"]
        assert messages[0]["failure"]["code"] == "quota"
        assert messages[1]["failure"] is None


def test_queue_migration_keeps_legacy_message_and_reply(tmp_path: Path) -> None:
    path = Settings(data_dir=tmp_path).database_path
    stamp = "2026-12-10T00:00:00+00:00"
    with closing(connect(path)) as db, db:
        for migration in MIGRATIONS[:9]:
            db.executescript(migration)
        db.execute("PRAGMA user_version=9")
        db.execute("INSERT INTO conversations (id, created_at) VALUES ('old', ?)", (stamp,))
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('a', 'old', 'user', 'old prompt', ?),"
            " ('b', 'old', 'assistant', 'old reply', ?)",
            (stamp, stamp),
        )
    store = ConversationStore(path)
    store.initialize()
    store.initialize()
    rows = store.list_messages("old")
    assert [(row.text, row.run_id) for row in rows] == [("old prompt", None), ("old reply", None)]


def test_start_failure_terminalizes_claim_and_preserves_accepted_response(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    asyncio.run(
        _start_failure_terminalizes_claim_and_preserves_accepted_response(tmp_path, monkeypatch)
    )


async def _start_failure_terminalizes_claim_and_preserves_accepted_response(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldReply()
    app = create_app(settings, held)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    original = ConversationStore.list_messages

    def broken_history(store: ConversationStore, conversation_id: str) -> list[Message]:
        monkeypatch.setattr(ConversationStore, "list_messages", original)
        raise sqlite3.OperationalError("test: cannot read after claim")

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        monkeypatch.setattr(ConversationStore, "list_messages", broken_history)
        failed = await client.post(path, headers=headers, json={"text": "never sent to provider"})
        assert failed.status_code == 201
        assert failed.json()["run_state"] == "error"
        second = await client.post(path, headers=headers, json={"text": "second"})
        assert second.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{second.json()['run_id']}/events", headers=headers)
        messages = (await client.get(path, headers=headers)).json()
        assert messages[0]["failure"] is not None
        assert messages[-1]["text"] == "reply to second"

        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), HANG_GUARD_SECONDS)
        blocked = await client.post(path, headers=headers, json={"text": "blocked"})
        final = await client.post(path, headers=headers, json={"text": "after blocked"})
        assert first.status_code == blocked.status_code == final.status_code == 201
        # The same failure from a completion callback must advance the queue, too.
        monkeypatch.setattr(ConversationStore, "list_messages", broken_history)
        held.finish_first.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{final.json()['run_id']}/events", headers=headers)
        messages = (await client.get(path, headers=headers)).json()
        assert messages[-3]["text"] == "blocked" and messages[-3]["failure"] is not None
        assert messages[-1]["text"] == "reply to after blocked"


def _hold_write(
    monkeypatch: MonkeyPatch, transaction: int, release: threading.Event
) -> asyncio.Future[int]:
    loop = asyncio.get_running_loop()
    main = threading.get_ident()
    ready: asyncio.Future[int] = loop.create_future()
    attempts = 0

    def hold(*_args: object) -> None:
        if not release.is_set():
            loop.call_soon_threadsafe(ready.set_result, threading.get_ident())
        if threading.get_ident() != main:  # Fail on main without hanging.
            release.wait(HANG_GUARD_SECONDS)

    def traced(path: Path) -> sqlite3.Connection:
        def trace(sql: str) -> None:
            nonlocal attempts
            if sql == "BEGIN IMMEDIATE":
                attempts += 1
                if attempts == transaction:
                    with closing(connect(path)) as writer:
                        writer.execute("BEGIN IMMEDIATE")
                        hold()
                        writer.rollback()

        db = connect(path)
        db.set_trace_callback(trace)
        return db

    if transaction == 3:
        monkeypatch.setattr("maxd.store.chat_queue.notify_run_changed", hold)
    else:
        monkeypatch.setattr("maxd.store.chat_queue.connect", traced)
    return ready


@pytest.mark.parametrize("transaction", [1, 2, 3], ids=["admit", "claim", "claimed"])
@pytest.mark.parametrize("action", ["next", "stop", "close"])
def test_a_busy_chat_writer_does_not_hold_the_loop_or_lose_a_cancelled_send(
    tmp_path: Path, monkeypatch: MonkeyPatch, transaction: int, action: str
) -> None:
    """Task 752: keep serving a queued send, Stop and shutdown across both writer waits."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        db = settings.database_path
        held = HeldReply()
        launcher = stop_launcher(settings, held, stop_limits(60, 60), None)
        chat = ConversationStore(db).create_conversation("chat")
        path = f"/v1/conversations/{chat.id}/messages"
        app = FastAPI()
        register_message_route(app.router, launcher, AttachmentStore(db, settings.attachments_dir))
        release = threading.Event()
        ready = _hold_write(monkeypatch, transaction, release)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first = asyncio.create_task(client.post(path, json={"text": "first"}))
            try:
                assert await ready != threading.get_ident()
                first.cancel()
                second = asyncio.create_task(client.post(path, json={"text": "second"}))
                await entered()
                assert not second.done()
                if action != "next":
                    second.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await second
                stop = asyncio.create_task(launcher.stop_all()) if action == "stop" else None
                close = asyncio.create_task(launcher.close()) if action == "close" else None
                await entered()
                assert not ((stop and stop.done()) or (close and close.done()))
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await first
            if stop:
                assert len(await stop) == 1 and not held.histories
            elif close:
                await close
                # Landq flake (task 849): another run can be in flight
                # beside the queued first send; force one here and pick
                # that send's run by id, never by unpacking all runs.
                RunStore(db).create_run(chat.id, kind="text_job")
                [first_message] = [
                    m for m in ConversationStore(db).list_messages(chat.id) if m.text == "first"
                ]
                [run] = [r for r in RunStore(db).list_in_flight() if r.id == first_message.run_id]
                assert RunStore(db).stream_batch(run.id, 0) == ("queued", False, [])
                assert not held.histories
                return
            else:
                await held.first_started.wait()
                assert (await second).json()["run_state"] == "queued"
                held.finish_first.set()
                await wait_idle(launcher)
                assert held.histories == [["first"], ["first", "reply to first", "second"]]
            await launcher.close()

    asyncio.run(asyncio.wait_for(scenario(), HANG_GUARD_SECONDS))
