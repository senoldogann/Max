"""The progress watchdog sees through view nonces, end to end (task 381).

A scroll-and-look loop at the end of a page stops the run with
``no_progress`` now that an unchanged screen compares identical despite
its fresh nonce. Looks judged while the owner holds the live view are
parked and never escalate. The verdict table itself is in
``tests/unit/test_progress.py``; the task 339 cases stay in
``test_progress_watchdog.py``.
"""

import asyncio
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.progress_watch import observed_result
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.store import ConversationStore
from maxd.store.approvals import ApprovalStore
from support.mcp_client import mcp_http_client
from support.progress_fixture import (
    fenced_view,
    finished_run,
    make_launcher,
    make_settings,
    serve_mcp,
    terminal_events,
)


class _EndOfPageTools:
    """A short page already scrolled to its end: every act reports no
    change and every look shows the same screen, each with a fresh nonce
    as the real adapter renders it."""

    def __init__(self) -> None:
        self.executions = 0

    async def act(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        self.executions += 1
        body = "# no change since the last observation (12 lines unchanged); the refs still hold"
        return ToolResult(fenced_view(body, self.executions), False)

    async def look(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        self.executions += 1
        return ToolResult(fenced_view("End of page", 100 + self.executions), False)

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (ToolSpec("browser_act", "Act on the page.", {"type": "object"}), self.act),
                (ToolSpec("browser_look", "Read the page.", {"type": "object"}), self.look),
            )
        )


class _ScrollLoopProvider:
    """Scrolls and looks at the end of a short page three rounds, then
    tries to finish anyway."""

    def __init__(self, tokens: RunTokens, tool: _EndOfPageTools) -> None:
        self.tokens = tokens
        self.tool = tool
        self.results: list[ToolResult] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, choice
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        registry = self.tool.registry()
        scroll: JsonObject = {"steps": [{"action": "scroll", "scroll_y": 800}]}
        for _ in range(3):
            for name, arguments in (("browser_act", scroll), ("browser_look", {})):
                result = await registry.call(run, name, arguments)
                self.results.append(observed_result(run, name, arguments, result, False))
        yield TextDelta("done anyway")
        yield Done()


def test_an_end_of_page_scroll_and_look_loop_stops_the_run(tmp_path: Path) -> None:
    """Task 381 acceptance: the loop ends with ``no_progress`` at the
    sixth call, well before the wall clock; before the fix the fresh
    nonce on every view kept every verdict ok."""
    settings = make_settings(tmp_path)
    tokens = RunTokens()
    provider = _ScrollLoopProvider(tokens, _EndOfPageTools())
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)

    async def scenario() -> str:
        launcher = make_launcher(settings, provider, tokens, broker)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "read the page", None, ())
        assert run_id is not None
        assert (await finished_run(settings, run_id)).status == "error"
        await launcher.close()
        return run_id

    run_id = asyncio.run(scenario())
    texts = [result.text for result in provider.results]
    assert all("Progress check" not in text for text in texts[:3])
    assert "Progress check" in texts[3] and "ask the owner" not in texts[3]
    assert "ask the owner" in texts[4]
    assert texts[5].splitlines()[-1].startswith("Stopped:")
    [terminal] = terminal_events(settings, run_id)
    assert terminal["code"] == "no_progress"
    assert "alternate between browser_act and browser_look" in cast(str, terminal["message"])


def test_looks_under_the_owners_control_never_escalate(tmp_path: Path) -> None:
    """Task 381: while the owner holds the live view, polling an unchanged
    screen is waiting; the MCP endpoint parks those calls."""
    settings = make_settings(tmp_path)
    tool = _EndOfPageTools()
    tokens = RunTokens()
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    mcp = LocalMcp(browser, tool.registry(), tokens)
    run = RunContext("run-1", "full_auto", None, "fixture-chat")
    token = tokens.mint(run)
    browser.owner_control.take_over("run-1", "owner-1")

    async def scenario() -> list[str]:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            async with (
                serve_mcp(listener, settings, mcp) as endpoint,
                mcp_http_client(token) as http,
                streamable_http_client(endpoint, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                texts: list[str] = []
                for _ in range(8):
                    result = await session.call_tool("browser_look", {})
                    assert not result.isError
                    texts.append(
                        "\n".join(
                            item.text
                            for item in result.content
                            if isinstance(item, types.TextContent)
                        )
                    )
                return texts

    texts = asyncio.run(scenario())
    assert tool.executions == 8
    assert all("Progress check" not in text for text in texts)
