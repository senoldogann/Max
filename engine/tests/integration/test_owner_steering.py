"""Owner steering (task 340): a message sent mid-run joins the running reply.

The store claim is exercised on real SQLite, and the delivery through a
real MCP tool call of a busy chat run: the next tool result carries the
owner's words, the queued run ends done and steered, and no second run
starts. With no tool boundary the queued run starts next, as before.
"""

import asyncio
import socket
import threading
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, closing
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import create_app, create_app_with_mcp
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta, ToolCall
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, connect
from maxd.store.activity import ActivityStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from maxd.store.chat_steering import claim_steered_messages
from support.mcp_client import mcp_http_client
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS

_PROVIDER = "claude-subscription"


def _chat(path: Path, *texts: str) -> tuple[str, list[str]]:
    """A conversation with one queued owner run per text, in order."""
    chat = ConversationStore(path).create_conversation("chat")
    runs: list[str] = []
    for text in texts:
        run_id = accept_chat_message(path, chat.id, text, _PROVIDER, None, ())
        assert run_id is not None
        runs.append(run_id)
    return chat.id, runs


def _insert_run(path: Path, conversation_id: str, status: str, schedule_id: str | None) -> str:
    run_id = f"run-{status}-{schedule_id}"
    with closing(connect(path)) as db, db:
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id)"
            " VALUES (?, ?, ?, '2026-01-01T00:00:00+00:00', ?)",
            (run_id, conversation_id, status, schedule_id),
        )
    return run_id


def test_claim_takes_queued_owner_messages_in_order_and_ends_their_runs(
    tmp_path: Path,
) -> None:
    path = tmp_path / "max.db"
    _, (first, second, third) = _chat(path, "first", "stop, use X instead", "and Y")
    running = claim_next_chat_message(path, _chat_id(path, first))
    assert running is not None and running.id == first

    claimed = claim_steered_messages(path, first)

    assert [(item.run_id, item.text) for item in claimed] == [
        (second, "stop, use X instead"),
        (third, "and Y"),
    ]
    store = RunStore(path)
    for steered_id in (second, third):
        steered = store.get_run(steered_id)
        assert steered is not None
        assert steered.status == "done"
        assert steered.steered_into == first
        assert steered.finished_at is not None
        assert [event.type for event in store.list_events(steered_id, 0)] == ["done"]
        _, started, _ = store.stream_batch(steered_id, 0)
        assert started
    # A second claim at a later boundary finds nothing left.
    assert claim_steered_messages(path, first) == []
    # The steered runs get no activity row; the running one still does.
    items = ActivityStore(path).list_items_with_running(10)
    assert [item.id for item in items] == [first]


def _chat_id(path: Path, run_id: str) -> str:
    run = RunStore(path).get_run(run_id)
    assert run is not None
    return run.require_conversation_id()


def test_claim_only_while_running_and_only_in_the_same_chat(tmp_path: Path) -> None:
    path = tmp_path / "max.db"
    chat_id, (first, second) = _chat(path, "first", "steer")
    _, (elsewhere,) = _chat(path, "other chat")

    # Not running yet: nothing is claimed, the queue keeps its order.
    assert claim_steered_messages(path, first) == []
    running = claim_next_chat_message(path, chat_id)
    assert running is not None
    claimed = claim_steered_messages(path, first)
    assert [item.run_id for item in claimed] == [second]
    other = RunStore(path).get_run(elsewhere)
    assert other is not None and other.status == "queued" and other.steered_into is None


def test_a_scheduled_run_never_steers_and_is_never_steered(tmp_path: Path) -> None:
    path = tmp_path / "max.db"
    chat_id, (first, second) = _chat(path, "first", "steer")
    scheduled = _insert_run(path, chat_id, "running", "schedule-1")
    queued_scheduled = _insert_run(path, chat_id, "queued", "schedule-2")
    with closing(connect(path)) as db, db:
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id)"
            " VALUES ('m-sched', ?, 'user', 'scheduled prompt',"
            " '2026-01-01T00:00:00+00:00', ?)",
            (chat_id, queued_scheduled),
        )

    # The scheduled run's tool boundary claims nothing.
    assert claim_steered_messages(path, scheduled) == []
    running = claim_next_chat_message(path, chat_id)
    assert running is None  # the scheduled run holds the chat; claim by hand below
    with closing(connect(path)) as db, db:
        db.execute("UPDATE runs SET status = 'running' WHERE id = ?", (first,))
    claimed = claim_steered_messages(path, first)
    assert [item.run_id for item in claimed] == [second]
    left = RunStore(path).get_run(queued_scheduled)
    assert left is not None and left.status == "queued" and left.steered_into is None


def test_parallel_claims_deliver_exactly_once(tmp_path: Path) -> None:
    path = tmp_path / "max.db"
    chat_id, (first, second) = _chat(path, "first", "steer")
    assert claim_next_chat_message(path, chat_id) is not None
    barrier = threading.Barrier(2)
    results: list[list[str]] = []

    def claim() -> None:
        barrier.wait(timeout=HANG_GUARD_SECONDS)
        results.append([item.run_id for item in claim_steered_messages(path, first)])

    threads = [threading.Thread(target=claim) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=HANG_GUARD_SECONDS)
    assert sorted(results) == [[], [second]]


class _SteeringProvider:
    """A busy run that waits, then makes two tool calls and replies.

    With ``parallel`` the two calls run at once on two sessions, so both
    tool boundaries race for the steering claim.
    """

    def __init__(self, parallel: bool = False) -> None:
        self.parallel = parallel
        self.started = asyncio.Event()
        self.call_tool = asyncio.Event()
        self.histories: list[list[str]] = []
        self.tool_texts: list[list[str]] = []

    async def _call(self, mcp: McpConnection, call_id: str) -> list[str]:
        async with (
            mcp_http_client(mcp.token) as authorized,
            streamable_http_client(mcp.url, http_client=authorized) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            # As the CLI does: the call's id, which the stream named (review 529 r4, M1).
            result = await session.call_tool("echo", {}, meta={PROVIDER_CALL_ID_META: call_id})
        assert not result.isError
        return [item.text for item in result.content if isinstance(item, types.TextContent)]

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        self.started.set()
        await self.call_tool.wait()
        assert mcp is not None
        # The CLI writes each call's line before it calls the tool.
        yield ToolCall("call-1", "echo", "{}")
        yield ToolCall("call-2", "echo", "{}")
        if self.parallel:
            calls = (self._call(mcp, "call-1"), self._call(mcp, "call-2"))
            self.tool_texts = list(await asyncio.gather(*calls))
        else:
            self.tool_texts = [await self._call(mcp, "call-1"), await self._call(mcp, "call-2")]
        yield TextDelta("reply with X")
        yield Done()


class _OverlapEcho:
    """An echo that returns only once both parallel calls are inside it,
    so their steering claims really do race at the boundary."""

    def __init__(self) -> None:
        self.entered = 0
        self.both = asyncio.Event()

    async def __call__(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        self.entered += 1
        if self.entered == 2:
            self.both.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await self.both.wait()
        return ToolResult("tool result", False)


async def _echo(run: RunContext, arguments: JsonObject) -> ToolResult:
    return ToolResult("tool result", False)


@asynccontextmanager
async def _serve(listener: socket.socket, app: FastAPI) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("The Max test server did not start")
                await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


def test_owner_message_steers_the_busy_run_at_its_next_tool_call(tmp_path: Path) -> None:
    asyncio.run(_steers_at_tool_boundary(tmp_path))


@asynccontextmanager
async def _steering_client(
    tmp_path: Path, provider: _SteeringProvider, handler: Handler
) -> AsyncGenerator[httpx.AsyncClient]:
    registry = ToolRegistry(((ToolSpec("echo", "Echo.", {"type": "object"}), handler),))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
        mcp = LocalMcp(
            BrowserService(
                BrowserConfig(tmp_path / "profile", tmp_path / "runs"),
                None,
                HANDOFF_KEEP_SECONDS,
            ),
            registry,
            RunTokens(),
            steering_database=settings.database_path,
        )
        app = create_app_with_mcp(settings, provider, mcp)
        token = DeviceTokenStore(settings.database_path).create_device_token("Mac")
        headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
        async with (
            _serve(listener, app),
            asyncio.timeout(HANG_GUARD_SECONDS),
            httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{settings.port}",
                headers=headers,
                timeout=HANG_GUARD_SECONDS,
                trust_env=False,
            ) as client,
        ):
            yield client


async def _busy_chat(
    client: httpx.AsyncClient, provider: _SteeringProvider
) -> tuple[str, str, str]:
    """A running first message and a queued steering message; ids returned."""
    created = await client.post("/v1/conversations", json={})
    path = f"/v1/conversations/{created.json()['id']}/messages"
    first = await client.post(path, json={"text": "use the first plan"})
    await asyncio.wait_for(provider.started.wait(), HANG_GUARD_SECONDS)
    steering = await client.post(path, json={"text": "stop, use X instead"})
    assert steering.status_code == 201
    assert steering.json()["run_state"] == "queued"
    return path, str(first.json()["run_id"]), str(steering.json()["run_id"])


async def _steers_at_tool_boundary(tmp_path: Path) -> None:
    provider = _SteeringProvider()
    async with _steering_client(tmp_path, provider, _echo) as client:
        path, first_id, steered_id = await _busy_chat(client, provider)
        provider.call_tool.set()
        events = await client.get(f"/v1/runs/{first_id}/events")
        assert "event: done" in events.text

        # Exactly one tool result carried the note, after the result text.
        assert provider.tool_texts[0][0] == "tool result"
        assert len(provider.tool_texts[0]) == 2
        note = provider.tool_texts[0][1]
        assert "while you were working" in note
        assert "<owner_message>\nstop, use X instead\n</owner_message>" in note
        assert provider.tool_texts[1] == ["tool result"]
        # No second run started; the one reply answers both messages.
        assert provider.histories == [["use the first plan"]]

        steered_events = await client.get(
            f"/v1/runs/{steered_id}/events", params={"include_started": "true"}
        )
        assert "event: started" in steered_events.text
        assert "event: done" in steered_events.text
        history = (await client.get(path)).json()
        assert [row["text"] for row in history] == [
            "use the first plan",
            "stop, use X instead",
            "reply with X",
        ]
        assert history[1]["run_state"] == "done"
        assert history[1]["steered_into"] == first_id
        assert "steered_into" not in history[0]
        activity = await client.get("/v1/activity", params={"limit": 10, "include_running": "true"})
        assert steered_id not in [row["id"] for row in activity.json()]


def test_parallel_tool_calls_deliver_the_owner_note_exactly_once(tmp_path: Path) -> None:
    asyncio.run(_parallel_tool_calls(tmp_path))


async def _parallel_tool_calls(tmp_path: Path) -> None:
    provider = _SteeringProvider(parallel=True)
    async with _steering_client(tmp_path, provider, _OverlapEcho()) as client:
        _, first_id, steered_id = await _busy_chat(client, provider)
        provider.call_tool.set()
        events = await client.get(f"/v1/runs/{first_id}/events")
        assert "event: done" in events.text
        notes = [texts for texts in provider.tool_texts if len(texts) > 1]
        assert len(provider.tool_texts) == 2
        assert all(texts[0] == "tool result" for texts in provider.tool_texts)
        assert len(notes) == 1
        assert "<owner_message>\nstop, use X instead\n</owner_message>" in notes[0][1]
        assert provider.histories == [["use the first plan"]]
        steered = RunStore(Settings(data_dir=tmp_path).database_path).get_run(steered_id)
        assert steered is not None
        assert steered.status == "done" and steered.steered_into == first_id


class _HeldProvider:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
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
            self.started.set()
            await self.finish.wait()
        yield TextDelta(f"reply to {owner_text(messages[-1])}")
        yield Done()


def test_without_a_tool_boundary_the_queued_run_starts_next(tmp_path: Path) -> None:
    asyncio.run(_no_boundary(tmp_path))


async def _no_boundary(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = _HeldProvider()
    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("Mac")
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(provider.started.wait(), HANG_GUARD_SECONDS)
        second = await client.post(path, headers=headers, json={"text": "second"})
        provider.finish.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            events = await client.get(f"/v1/runs/{second.json()['run_id']}/events", headers=headers)
        assert "event: done" in events.text
        assert provider.histories == [
            ["first"],
            ["first", "reply to first", "second"],
        ]
        history = (await client.get(path, headers=headers)).json()
        assert "steered_into" not in history[1]
        assert first.status_code == second.status_code == 201
