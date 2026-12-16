"""Golden test (task 691): an instant ``open`` stores what a CLI run stores.

The same ``desktop_act`` call, allowed and Block-refused, runs once
through the instant provider (no model; the provider handed to
``execute_run`` would fail if called) and once through a scripted
provider that calls the tool over MCP exactly as the Claude CLI does.
Stored run events, ``step_refused``, the tool digest and the activity
row must match apart from ids, times and the look nonce; the chat is
tainted afterwards either way.
"""

import asyncio
import json
import re
import socket
import sqlite3
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic
from typing import cast

import pytest
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from maxd.activity.feed import activity_items
from maxd.agent.instant.grammar import InstantIntent
from maxd.agent.tools.mcp_server import MCP_PATH, PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.memory import MemoryTools
from maxd.api.app import create_app_with_approvals
from maxd.api.run_execute import (
    RunPlan,
    RunToolAccess,
    execute_run,
    finish_existing_run,
    keep_event,
)
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.view import AxNode
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderEvent,
    ProviderPrompt,
    TextDelta,
    ToolCall,
    ToolResult,
)
from maxd.store import ConversationStore, RunStore
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.run_queue import MessageRun, enqueue
from support.mcp_client import mcp_http_client
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_ARGUMENTS: dict[str, object] = {"steps": [{"action": "open", "app": "TextEdit"}]}


class _Driver:
    def __init__(self) -> None:
        self.front = "com.apple.TextEdit"
        self.applied: list[str] = []

    def identify(self, app: str | None) -> str:
        return app or self.front

    def window_key(self, app: str | None) -> int | None:
        return 42

    def resolve_open(self, app: str) -> ResolvedApp:
        if "." in app:
            # A bundle id (the front app): its shown name is the last part.
            return ResolvedApp(app, app.rsplit(".", 1)[-1])
        return ResolvedApp("com.apple.TextEdit", "TextEdit")

    def read(self, app: str | None) -> Snapshot:
        return Snapshot(app or self.front, 2, AxNode("AXWindow", 1, title="Untitled"), False)

    def focus(self, app: str) -> str:
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        from maxd.action_identity import ActionIdentity

        return PreparedControl(
            ActionIdentity(snapshot.app, None, step.key, ()),
            lambda: self.applied.append(f"{step.key} in {snapshot.app}"),
        )

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no ref step in this test")


class _NeverProvider:
    """The configured provider: an instant run must never call it."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncGenerator[ProviderEvent]:
        raise AssertionError("the model provider was called for an instant run")
        yield Done()  # pragma: no cover


class _CliProvider:
    """A scripted CLI: name the call, make it over MCP, echo the result."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncGenerator[ProviderEvent]:
        assert mcp is not None
        yield ToolCall("cli-call-1", "desktop_act", json.dumps(_ARGUMENTS))
        async with (
            mcp_http_client(mcp.token) as http,
            streamable_http_client(mcp.url, http_client=http) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            result = await session.call_tool(
                "desktop_act", _ARGUMENTS, meta={PROVIDER_CALL_ID_META: "cli-call-1"}
            )
        text = "\n".join(i.text for i in result.content if isinstance(i, TextContent))
        yield ToolResult("cli-call-1", text, bool(result.is_error))
        yield TextDelta(f"That didn't work: {text}" if result.is_error else "Opened TextEdit.")
        yield Done()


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


def _normalize(value: object) -> object:
    if isinstance(value, dict):
        items = cast("dict[object, object]", value).items()
        return {
            key: _normalize(item)
            for key, item in items
            if not (isinstance(key, str) and key.endswith("_id"))
            and key not in {"id", "duration_ms", "started_at", "created_at", "at"}
        }
    if isinstance(value, list):
        return [_normalize(item) for item in cast("list[object]", value)]
    if isinstance(value, str):
        return re.sub(r"nonce=\"[0-9a-f]+\"", 'nonce="x"', value)
    return value


def _stored(fixture: PolicyFixture, run_id: str, conversation_id: str) -> dict[str, object]:
    store = RunStore(fixture.settings.database_path)
    run = store.get_run(run_id)
    assert run is not None
    events = store.list_events(run_id, 0)
    with sqlite3.connect(fixture.settings.database_path) as db:
        digest = db.execute(
            "SELECT tool_digest FROM messages WHERE conversation_id = ? AND role = 'assistant'",
            (conversation_id,),
        ).fetchone()
    [item] = activity_items([run], events, {run_id: "open TextEdit"}, {}, {}, None)
    return {
        "events": _normalize([event.data for event in events]),
        "digest": _normalize(digest[0] if digest else None),
        "activity": (item.kind, item.state, item.actions, item.can_resume, item.refusal),
        "tainted": ConversationTaintStore(fixture.settings.database_path).is_tainted(
            conversation_id
        ),
    }


async def _approve_pending(fixture: PolicyFixture) -> None:
    """Allow every card the run raises, as the owner tapping Allow would."""
    while True:
        for card in fixture.store.list(["pending"], 10):
            _ = fixture.broker.decide(card.id, True, fixture.device_id, None)
        await asyncio.sleep(0.01)


def _reply_text(events: object) -> str:
    return "".join(
        str(event["text"])
        for event in cast(list[dict[str, object]], events)
        if event["type"] == "text_delta"
    )


def _golden(
    tmp_path: Path,
    blocked: bool,
    intent: InstantIntent | None = None,
    front: str = "com.apple.TextEdit",
) -> tuple[list[str], str]:
    applied: list[str] = []
    replies: list[str] = []

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        if blocked:
            fixture.set_policy("desktop_control", "block")
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        files.ensure_seeded()
        driver = _Driver()
        driver.front = front
        driver.applied = []
        # A chord is the run's own desktop_act, which taints the chat before
        # the gate looks (an instant run takes no look of its own, task 691),
        # so the gate asks and this owner allows it.
        approver = asyncio.create_task(_approve_pending(fixture)) if intent is not None else None
        desktop = DesktopService(driver, monotonic)
        browser = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        registry = tool_registry(
            fixture.settings,
            browser,
            desktop,
            fixture.gate,
            MemoryTools(files, fixture.gate, tmp_path / "backups", fixture.settings.database_path),
        )
        mcp = LocalMcp(
            browser, registry, fixture.tokens, steering_database=fixture.settings.database_path
        )
        app = create_app_with_approvals(fixture.settings, _NeverProvider(), mcp, fixture.broker)
        try:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                url = f"http://127.0.0.1:{listener.getsockname()[1]}{MCP_PATH}"
                async with _serve(listener, app):
                    stored: list[dict[str, object]] = []
                    for instant in (True, False):
                        conversation = ConversationStore(
                            fixture.settings.database_path
                        ).create_conversation("instant golden")
                        record = enqueue(
                            fixture.settings.database_path,
                            MessageRun(
                                conversation.id,
                                "open TextEdit",
                                "claude-subscription",
                                "full_auto",
                                None,
                            ),
                        )
                        assert record is not None
                        plan = RunPlan(
                            prompt=lambda: ProviderPrompt(
                                [ChatMessage("user", "open TextEdit")], "system"
                            ),
                            access=RunToolAccess(url, fixture.tokens),
                            keep=keep_event,
                            choice=fixture.settings.claude_choice,
                            keep_tool_digest=True,
                            instant=(intent or InstantIntent("open", "TextEdit", None, None))
                            if instant
                            else None,
                        )
                        provider = _NeverProvider() if instant else _CliProvider()
                        await execute_run(
                            fixture.settings,
                            provider,
                            fixture.broker,
                            record,
                            plan,
                            None,
                            None,
                            True,
                            finish_existing_run,
                        )
                        stored.append(_stored(fixture, record.id, conversation.id))
                        if instant:
                            replies.append(_reply_text(stored[-1]["events"]))
                    if intent is None:
                        assert stored[0] == stored[1]
                        types = [e["type"] for e in stored[0]["events"]]  # type: ignore[index]
                        assert ("step_refused" in types) is blocked
                    assert stored[0]["tainted"] is True
        finally:
            if approver is not None:
                _ = approver.cancel()
            applied.extend(driver.applied)
            await desktop.close()

    asyncio.run(scenario())
    return applied, replies[0]


@pytest.fixture(autouse=True)
def _english_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scripted CLI replies in English, so the instant reply must too.

    Found on the lead's Turkish Mac (task 691): the instant provider read the
    system locale and answered "TextEdit açıldı.", which never matched.
    """
    monkeypatch.setattr("maxd.api.run_execute.system_locale", lambda: "en_US")


def test_instant_open_matches_scripted_cli(tmp_path: Path) -> None:
    _golden(tmp_path, blocked=False)


def test_instant_open_blocked_matches_scripted_cli(tmp_path: Path) -> None:
    _golden(tmp_path, blocked=True)


def test_instant_chord_acts_on_the_front_app_and_names_it(tmp_path: Path) -> None:
    applied, reply = _golden(
        tmp_path,
        blocked=False,
        intent=InstantIntent("next_tab", None, ("control", "tab"), None),
        front="com.apple.Safari",
    )
    assert applied == ["ctrl+tab in com.apple.Safari"]
    assert reply == "Next tab in Safari."


def test_instant_chord_refuses_a_terminal_front_app(tmp_path: Path) -> None:
    applied, _ = _golden(
        tmp_path,
        blocked=False,
        intent=InstantIntent("next_tab", None, ("control", "tab"), None),
        front="com.apple.Terminal",
    )
    assert applied == []
