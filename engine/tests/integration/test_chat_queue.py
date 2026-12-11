"""The paired chat API admits messages durably before running them in order."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import httpx

from maxd.api import create_app
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import MIGRATIONS, ConversationStore, DeviceTokenStore, RunStore, connect


class HeldReply:
    def __init__(self, fail_first: bool = False) -> None:
        self.fail_first = fail_first
        self.first_started = asyncio.Event()
        self.finish_first = asyncio.Event()
        self.histories: list[list[str]] = []

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([item.text for item in messages])
        if messages[-1].text == "first":
            self.first_started.set()
            await self.finish_first.wait()
            if self.fail_first:
                yield Error("quota", "test quota")
                return
        yield TextDelta(f"reply to {messages[-1].text}")
        yield Done()


def test_two_devices_send_into_one_ordered_chat(tmp_path: Path) -> None:
    asyncio.run(_two_devices_send_into_one_ordered_chat(tmp_path))


async def _two_devices_send_into_one_ordered_chat(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = HeldReply()
    app = create_app(settings, provider)
    devices = DeviceTokenStore(settings.database_path)
    mac = {"Authorization": f"Bearer {devices.create_device_token('Mac')}"}
    phone = {"Authorization": f"Bearer {devices.create_device_token('iPhone')}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=mac, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=mac, json={"text": "first"})
        assert first.status_code == 201
        await asyncio.wait_for(provider.first_started.wait(), 2)
        second = await client.post(path, headers=phone, json={"text": "second"})
        third = await client.post(path, headers=mac, json={"text": "third"})
        assert second.status_code == third.status_code == 201
        run_id = str(second.json()["run_id"])
        queued = RunStore(settings.database_path).get_run(run_id)
        assert queued is not None
        assert queued.status == "queued"

        provider.finish_first.set()
        async with asyncio.timeout(4):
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
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), 2)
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
        async with asyncio.timeout(4):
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
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), 2)
        message = {"text": "paused", "message_id": "425d4210-ec49-4394-b701-61e1903e70af"}
        second = await client.post(path, headers=headers, json=message)
        duplicate = await client.post(path, headers=headers, json=message)
        conflicting = await client.post(
            path, headers=headers, json={**message, "text": "different"}
        )
        assert first.status_code == second.status_code == duplicate.status_code == 201
        assert second.json() == duplicate.json()
        assert conflicting.status_code == 409
        stopped = await client.post("/v1/runs/stop", headers=headers)
        assert stopped.status_code == 200
        assert stopped.json()["stopped"] == [first.json()["run_id"], second.json()["run_id"]]
        third = await client.post(path, headers=headers, json={"text": "next conversation turn"})
        async with asyncio.timeout(4):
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
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.first_started.wait(), 2)
        second = await client.post(path, headers=headers, json={"text": "second"})
        assert first.status_code == second.status_code == 201
        held.finish_first.set()
        async with asyncio.timeout(4):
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
