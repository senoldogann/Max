"""A refused step records one ``step_refused`` run event (task 387).

Found by task 367 part 2a: a step the engine refused before any card
(policy Block, unreadable policy, owner control, a native hard deny, a
change too large to show on a card) left no trace the owner could see;
only the model got the refusal text. The registry ``main.tool_registry``
builds records each distinct refusal once per run, through the real
gate, broker and tools; the blocked case also runs over a real
``LocalMcp`` request.
"""

import asyncio
import json
import socket
import sqlite3
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from time import monotonic

import uvicorn
from fastapi import FastAPI
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunContext
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import ToolRegistry, ToolResult
from maxd.api.app import create_app_with_approvals
from maxd.approvals.types import Approval
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.view import AxNode
from maxd.json_types import JsonObject
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from support.mcp_client import mcp_http_client
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS


class _Driver:
    """A desktop driver over one button; ``on_prepare`` runs mid-dispatch."""

    def __init__(self) -> None:
        self.applied: list[str] = []
        self.on_prepare: Callable[[], None] | None = None

    def identify(self, app: str | None) -> str:
        return app or "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return 42

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title="Send"), False)

    def focus(self, app: str) -> str:
        self.applied.append(f"focus:{app}")
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        self.applied.append(f"open:{app}")
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        if self.on_prepare is not None:
            self.on_prepare()
        return PreparedControl(
            ActionIdentity("test.editor", "AXButton", "Send", ()),
            lambda: self.applied.append("click"),
        )


class _Provider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncGenerator[StreamEvent]:
        yield Done()


class _Harness:
    """The daemon's own registry over an isolated store and a fake desktop."""

    def __init__(self, tmp_path: Path) -> None:
        self.fixture = PolicyFixture(tmp_path, 30)
        self.files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        self.files.ensure_seeded()
        self.driver = _Driver()
        self.desktop = DesktopService(self.driver, monotonic)
        self.browser = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        self.registry: ToolRegistry = tool_registry(
            self.fixture.settings,
            self.browser,
            self.desktop,
            self.fixture.gate,
            MemoryTools(
                self.files,
                self.fixture.gate,
                tmp_path / "memory-backups",
                self.fixture.settings.database_path,
            ),
        )

    async def close(self) -> None:
        await self.desktop.close()

    def refused_events(self, run: RunContext) -> list[JsonObject]:
        with sqlite3.connect(self.fixture.settings.database_path) as connection:
            rows = connection.execute(
                "SELECT data FROM run_events WHERE run_id = ? AND type = 'step_refused'"
                " ORDER BY id ASC",
                (run.run_id,),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    async def write_memory(self, run: RunContext, content: str = "secret plan") -> ToolResult:
        return await self.registry.call(
            run,
            "memory_edit",
            {
                "ops": [
                    {
                        "kind": "add",
                        "section": "Preferences",
                        "key": "secret-plan",
                        "text": content,
                        "source": "said",
                    }
                ]
            },
        )


@asynccontextmanager
async def _serve(listener: socket.socket, app: FastAPI) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


def _text(result: types.CallToolResult) -> str:
    return "\n".join(item.text for item in result.content if isinstance(item, types.TextContent))


def test_blocked_step_records_one_event_over_real_local_mcp(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            harness.fixture.set_policy("memory", "block")
            mcp = LocalMcp(harness.browser, harness.registry, harness.fixture.tokens)
            app = create_app_with_approvals(
                harness.fixture.settings, _Provider(), mcp, harness.fixture.broker
            )
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
                # The run starts after the app: startup recovery would
                # end a run stored before it, and a terminal run records
                # no event.
                async with _serve(listener, app):
                    run = harness.fixture.run("full_auto")
                    async with (
                        mcp_http_client(harness.fixture.token_for(run)) as authorized,
                        streamable_http_client(
                            f"http://127.0.0.1:{port}{MCP_PATH}", http_client=authorized
                        ) as (read, write, _),
                        ClientSession(read, write) as session,
                    ):
                        await session.initialize()
                        result = await session.call_tool(
                            "memory_edit",
                            {
                                "ops": [
                                    {
                                        "kind": "add",
                                        "section": "Preferences",
                                        "key": "secret-plan",
                                        "text": "secret plan",
                                        "source": "said",
                                    }
                                ]
                            },
                        )
            assert result.isError and "Blocked by permissions: memory" in _text(result)
            [event] = harness.refused_events(run)
            assert event["type"] == "step_refused"
            assert event["tool"] == "memory_edit"
            assert event["reason"] == "blocked_by_policy"
            assert event["categories"] == ["memory"]
            assert event["title_key"] == "memory_edit"
            assert event["title_args"] == {
                "site": "",
                "app": "",
                "control": "",
                "goal": "",
                "file": "MEMORY.md",
            }
            # No private text: the refused content never enters the event.
            assert "secret plan" not in json.dumps(event)
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_fifty_retries_of_one_blocked_action_record_one_event(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            harness.fixture.set_policy("memory", "block")
            run = harness.fixture.run("full_auto")
            for _ in range(50):
                result = await harness.write_memory(run)
                assert result.is_error
            [event] = harness.refused_events(run)
            assert event["reason"] == "blocked_by_policy"
            # A distinct refusal in the same run records its own event.
            harness.fixture.set_policy("desktop_control", "block")
            look = await harness.registry.call(run, "desktop_look", {})
            assert look.is_error
            events = harness.refused_events(run)
            assert [item["reason"] for item in events] == [
                "blocked_by_policy",
                "blocked_by_policy",
            ]
            assert events[1]["categories"] == ["desktop_control"]
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_unreadable_policy_records_policy_unreadable(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            run = harness.fixture.run("full_auto")
            with sqlite3.connect(harness.fixture.settings.database_path) as connection, connection:
                connection.execute("DELETE FROM permission_policy WHERE id = 1")
            result = await harness.write_memory(run)
            assert result.is_error and "unreadable" in result.text
            [event] = harness.refused_events(run)
            assert event["reason"] == "policy_unreadable"
            assert event["categories"] == ["memory"]
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_owner_control_records_owner_control(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            run = harness.fixture.run("full_auto")
            harness.browser.owner_control.take_over(run.run_id, "live-1")
            result = await harness.registry.call(
                run, "desktop_act", {"steps": [{"action": "focus", "app": "test.editor"}]}
            )
            assert result.is_error and "owner_has_control" in result.text
            [event] = harness.refused_events(run)
            assert event["reason"] == "owner_control"
            assert event["tool"] == "desktop_act"
            assert harness.driver.applied == []
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_hard_denied_self_control_records_hard_denied(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            run = harness.fixture.run("full_auto")
            result = await harness.registry.call(
                run, "desktop_act", {"steps": [{"action": "focus", "app": "dev.senoldogan.max"}]}
            )
            assert result.is_error and "cannot control itself" in result.text
            [event] = harness.refused_events(run)
            assert event["reason"] == "hard_denied"
            assert event["categories"] == ["desktop_control"]
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_card_fit_refusal_records_unshowable(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            run = harness.fixture.run("full_auto")
            result = await harness.registry.call(
                run,
                "memory_write",
                {
                    "file": "soul",
                    "revision": harness.files.snapshot("soul").revision,
                    "content": "x" * 400 + "\n",
                },
            )
            assert result.is_error and "too large" in result.text
            [event] = harness.refused_events(run)
            assert event["reason"] == "unshowable"
            assert event["title_key"] == "memory_edit"
            assert (
                isinstance(event["title_args"], dict) and event["title_args"]["file"] == "SOUL.md"
            )
            assert "xxxx" not in json.dumps(event)
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_scheduled_memory_write_records_hard_denied(tmp_path: Path) -> None:
    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            run = replace(harness.fixture.run("full_auto"), schedule_id="schedule-1")
            result = await harness.write_memory(run)
            assert result.is_error and "Scheduled runs cannot write memory" in result.text
            [event] = harness.refused_events(run)
            assert event["reason"] == "hard_denied"
            assert event["tool"] == "memory_edit"
            assert event["categories"] == ["memory"]
            assert event["title_key"] == "memory_edit"
            assert (
                isinstance(event["title_args"], dict) and event["title_args"]["file"] == "MEMORY.md"
            )
        finally:
            await harness.close()

    asyncio.run(scenario())


def test_mid_dispatch_block_records_blocked_by_policy(tmp_path: Path) -> None:
    """A Block landing after the gate answered refuses the step mid-dispatch."""

    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            run = harness.fixture.run("full_auto")
            look = await harness.registry.call(run, "desktop_look", {})
            assert not look.is_error
            assert run.taint.is_set(), "the real desktop look wrapper marks outside content"
            # The Block lands while the step is being prepared, after the
            # gate allowed it: the live re-check refuses the input.
            harness.driver.on_prepare = lambda: harness.fixture.set_policy(
                "desktop_control", "block"
            )
            task = asyncio.create_task(
                harness.registry.call(
                    run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]}
                )
            )
            pending = await _pending_card(harness.fixture)
            assert (
                harness.fixture.broker.decide(pending.id, True, harness.fixture.device_id, None)
                is not None
            )
            result = await task
            assert result.is_error
            assert harness.driver.applied == []
            [event] = harness.refused_events(run)
            assert event["reason"] == "blocked_by_policy"
            # Every applicable category rides along: the click is also a send.
            assert (
                isinstance(event["categories"], list) and "desktop_control" in event["categories"]
            )
        finally:
            await harness.close()

    asyncio.run(scenario())


async def _pending_card(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (cards := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [pending] = cards
    return pending


def test_owner_denied_card_records_no_event(tmp_path: Path) -> None:
    """The resolved card already says Denied; no step_refused joins it."""

    async def scenario() -> None:
        harness = _Harness(tmp_path)
        try:
            harness.fixture.set_policy("memory", "ask")
            run = harness.fixture.run("full_auto")
            task = asyncio.create_task(harness.write_memory(run))
            pending = await _pending_card(harness.fixture)
            assert (
                harness.fixture.broker.decide(pending.id, False, harness.fixture.device_id, None)
                is not None
            )
            result = await task
            assert result.is_error
            assert harness.refused_events(run) == []
        finally:
            await harness.close()

    asyncio.run(scenario())
