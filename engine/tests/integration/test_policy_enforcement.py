"""Policy enforcement in the gate, on an isolated store (task 156).

Blocked and asking actions go through the real gate, broker and tools;
the browser/desktop/memory cases also run over a real LocalMcp request.
"""

import asyncio
import socket
import sqlite3
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.action_identity import ActionIdentity
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.recall import RecallTools
from maxd.api.app import create_app_with_approvals
from maxd.api.auth import API_VERSION
from maxd.approvals.types import Approval
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.view import AxNode
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.store import DeviceTokenStore
from maxd.store.policy import CategoryId
from support.mcp_client import mcp_http_client
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_SEND = ToolTarget("https://mail.example/", "click", "button", "Send reply")


class _Driver:
    def __init__(self) -> None:
        self.applied: list[str] = []

    def identify(self, app: str | None) -> str:
        return "test.editor"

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
        self.applied.append("restore_focus")
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        return PreparedControl(
            ActionIdentity("test.editor", "AXButton", "Send", ()),
            lambda: self.applied.append("click"),
        )


def test_blocked_desktop_act_applies_no_step(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        driver = _Driver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, fixture.gate, None).registry()
            run = fixture.run("full_auto")
            assert not (await tools.call(run, "desktop_look", {})).is_error
            fixture.set_policy("desktop_control", "block")
            result = await tools.call(
                run, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]}
            )
            assert result.is_error and "Blocked by permissions: desktop_control" in result.text
            assert "Do not retry" in result.text
            assert driver.applied == []
            look = await tools.call(run, "desktop_look", {})
            assert look.is_error and "desktop_control" in look.text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(scenario())


def test_ask_and_block_apply_in_full_auto(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        pending = await _pending_card(fixture)
        assert pending.category == "send"
        assert pending.categories == ("web_browsing", "send")
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        assert (await task).allowed

        fixture.set_policy("send", "block")
        refused = await fixture.gate.check(fixture.run("full_auto"), "browser_act", _SEND)
        assert not refused.allowed
        assert "Blocked by permissions: send" in refused.reason
        assert "Do not retry" in refused.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_overlapping_categories_block_beats_ask(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        target = ToolTarget("", "click", "AXButton", "Send", app_bundle_id="com.apple.mail")
        # Mac control allowed (Inherit) does not override a Send Ask.
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        task = asyncio.create_task(fixture.gate.check(run, "desktop_act", target))
        pending = await _pending_card(fixture)
        assert pending.categories == ("desktop_control", "send")
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await task).allowed

        # A Desktop Block refuses without a card, even while Send asks.
        fixture.set_policy("desktop_control", "block")
        refused = await fixture.gate.check(fixture.run("full_auto"), "desktop_act", target)
        assert "Blocked by permissions: desktop_control" in refused.reason
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_blocked_memory_write_leaves_the_file_unchanged(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        files.ensure_seeded()
        before = (tmp_path / "MEMORY.md").read_bytes()
        fixture.set_policy("memory", "block")
        tools = MemoryTools(
            files, fixture.gate, tmp_path / "memory-backups", tmp_path / "maxd.sqlite3"
        ).registry()
        result = await tools.call(
            fixture.run("full_auto"),
            "memory_edit",
            {
                "ops": [
                    {
                        "kind": "add",
                        "section": "Preferences",
                        "key": "tea",
                        "text": "Likes tea.",
                        "source": "said",
                    }
                ]
            },
        )
        assert result.is_error and "Blocked by permissions: memory" in result.text
        assert (tmp_path / "MEMORY.md").read_bytes() == before

    asyncio.run(scenario())


def test_memory_recall_never_asks_but_a_memory_block_refuses_it(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        tools = RecallTools(fixture.settings.database_path, fixture.gate).registry()
        run = fixture.run("full_auto")
        fixture.set_policy("memory", "ask")
        asked = await tools.call(run, "memory_recall", {"query": "tea"})
        assert not asked.is_error
        assert fixture.store.list(["pending"], 10) == []
        fixture.set_policy("memory", "block")
        refused = await tools.call(run, "memory_recall", {"query": "tea"})
        assert refused.is_error and "Blocked by permissions: memory" in refused.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_corrupt_policy_fails_closed_for_categorized_tools(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        with sqlite3.connect(fixture.settings.database_path) as connection, connection:
            connection.execute("DELETE FROM permission_policy WHERE id = 1")
        refused = await fixture.gate.check(
            run, "browser_navigate", ToolTarget("https://example.test/", "navigate")
        )
        assert not refused.allowed and "unreadable" in refused.reason
        assert "web_browsing" in refused.reason
        # Goal tools carry no category; an unreadable policy does not gate them.
        goal = await fixture.gate.check(run, "goal_list", ToolTarget("", "goal_list"))
        assert goal.allowed

    asyncio.run(scenario())


def test_self_control_is_hard_denied_at_the_gate(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        # Wrong case too: Launch Services resolves IDs case-insensitively.
        for bundle in (
            "dev.senoldogan.max",
            "dev.senoldogan.max.agent",
            "Dev.Senoldogan.Max",
            "DEV.SENOLDOGAN.MAX.AGENT",
        ):
            refused = await fixture.gate.check(
                run,
                "desktop_act",
                ToolTarget("", "click", "AXButton", "Stop", app_bundle_id=bundle),
            )
            assert not refused.allowed and "cannot control itself" in refused.reason
        # Looking at Max is not controlling it.
        look = await fixture.gate.check(
            run, "desktop_look", ToolTarget("", "look", app_bundle_id="dev.senoldogan.max")
        )
        assert look.allowed
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


class _Provider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncGenerator[StreamEvent]:
        yield Done()


def test_mid_run_block_expires_the_card_and_refuses_the_next_step(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("send", "ask")
        # The app first: startup recovery would expire a card made before it.
        browser = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        )
        registry = MemoryTools(
            MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR),
            fixture.gate,
            tmp_path / "memory-backups",
            tmp_path / "maxd.sqlite3",
        ).registry()
        mcp = LocalMcp(browser, registry, fixture.tokens)
        app = create_app_with_approvals(fixture.settings, _Provider(), mcp, fixture.broker)
        devices = DeviceTokenStore(fixture.settings.database_path)
        token = devices.create_device_token("phone")
        run = fixture.run("full_auto")
        # An allowed decision's live check sees the later Block too.
        allowed = await fixture.gate.check(
            run, "browser_navigate", ToolTarget("https://example.test/", "navigate")
        )
        assert allowed.allowed and allowed.live is not None and allowed.live()
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        pending = await _pending_card(fixture)
        revision = fixture.policy.read().revision
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            patched = await client.patch(
                "/v1/policy/categories/send",
                json={"choice": "block"},
                headers={
                    "X-Max-API": str(API_VERSION),
                    "Authorization": f"Bearer {token}",
                    "If-Match": f'"{revision}"',
                },
            )
            assert patched.status_code == 200
        decision = await asyncio.wait_for(task, HANG_GUARD_SECONDS)
        assert not decision.allowed
        assert "Blocked by permissions: send" in decision.reason
        [expired] = fixture.store.list(["expired"], 10)
        assert expired.id == pending.id
        assert allowed.live is not None and allowed.live()
        refused = await fixture.gate.check(run, "browser_act", _SEND)
        assert not refused.allowed and "send" in refused.reason
        fixture.set_policy("web_browsing", "block")
        assert allowed.live is not None and not allowed.live()

    asyncio.run(scenario())


async def _pending_card(fixture: PolicyFixture) -> Approval:
    """The one pending card, once the gate has stored it.

    A fixed sleep raced the gate on a loaded CI runner (#321's engine job read
    no card after 50 ms), so this waits on the store under the hang guard.
    """
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (cards := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [pending] = cards
    return pending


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


async def _blocked_calls(session: ClientSession, port: int, revision: str) -> None:
    navigated = await session.call_tool(
        "browser_navigate", {"url": f"http://127.0.0.1:{port}/fixture"}
    )
    assert navigated.is_error and "web_browsing" in _text(navigated)
    acted = await session.call_tool(
        "desktop_act", {"steps": [{"action": "focus", "app": "test.editor"}]}
    )
    assert acted.is_error and "desktop_control" in _text(acted)
    wrote = await session.call_tool(
        "memory_write", {"file": "memory", "revision": revision, "content": "new\n"}
    )
    assert wrote.is_error and "memory" in _text(wrote)


def test_blocked_tools_over_real_local_mcp(tmp_path: Path) -> None:
    """Blocked navigation never reaches the fixture server; desktop and
    memory blocks refuse over the same real MCP transport."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        categories: tuple[CategoryId, ...] = ("web_browsing", "desktop_control", "memory")
        for category in categories:
            fixture.set_policy(category, "block")
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        files.ensure_seeded()
        before = (tmp_path / "MEMORY.md").read_bytes()
        driver = _Driver()
        service = DesktopService(driver, monotonic)
        browser = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        registry = (
            BrowserTools(browser, fixture.gate)
            .registry()
            .combined(DesktopTools(service, fixture.gate, None).registry())
            .combined(
                MemoryTools(
                    files, fixture.gate, tmp_path / "memory-backups", tmp_path / "maxd.sqlite3"
                ).registry()
            )
        )
        mcp = LocalMcp(browser, registry, fixture.tokens)
        app = create_app_with_approvals(fixture.settings, _Provider(), mcp, fixture.broker)
        hits: list[str] = []

        @app.get("/fixture")
        async def page() -> HTMLResponse:
            hits.append("fixture")
            return HTMLResponse("<h1>fixture</h1>")

        run = fixture.run("full_auto")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            async with (
                _serve(listener, app),
                mcp_http_client(fixture.token_for(run)) as authorized,
                streamable_http_client(
                    f"http://127.0.0.1:{port}{MCP_PATH}", http_client=authorized
                ) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                await _blocked_calls(session, port, files.snapshot("memory").revision)
        assert hits == []
        assert driver.applied == []
        assert (tmp_path / "MEMORY.md").read_bytes() == before
        await service.close()

    asyncio.run(scenario())


def test_unknown_stored_category_fails_closed(tmp_path: Path) -> None:
    fixture = PolicyFixture(tmp_path, 3)
    run = fixture.run("full_auto")
    with sqlite3.connect(fixture.settings.database_path) as connection, connection:
        connection.execute(
            "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
            " target_json, status, created_at) VALUES ('bogus', ?, 'browser_act', 'send',"
            " '[\"bogus\"]', 'Send', '{}', 'pending', '2026-12-11')",
            (run.run_id,),
        )
    with pytest.raises(ValueError, match="Unknown approval categor"):
        fixture.store.list(["pending"], 10)
    # A Block expires the unreadable card rather than leaving it allow-able.
    assert fixture.store.expire_category("send") == ("bogus",)
    assert fixture.store.list(["pending"], 10) == []
