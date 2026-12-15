"""Live: a real Claude CLI run searches the web through Max's ``web_search`` (task 351).

Marked ``live``; skipped where ``claude`` is not installed (CI). The lead runs it on
the Mac. The run is served only Max's search tool over the loopback MCP endpoint,
with the real DuckDuckGo backend; the CLI's own WebSearch is not offered.
"""

import asyncio
import json
import shutil
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI

from maxd.agent.prompt import base_system_prompt
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.web_search import WebSearchTools
from maxd.api import create_app_with_mcp
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, McpConnection, TextDelta, ToolCall
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_CLAUDE = shutil.which("claude")
_LIVE_TIMEOUT_SECONDS = 300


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


async def _live(tmp_path: Path, executable: Path) -> tuple[list[object], list[str]]:
    marked: list[str] = []

    async def mark(run: RunContext, tool: str) -> None:
        marked.append(tool)

    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    registry = WebSearchTools.on_this_mac(FullAutoGate(), mark).registry()
    mcp = LocalMcp(browser, registry, RunTokens())
    provider = ClaudeSubscriptionProvider(executable, tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = int(listener.getsockname()[1])
        token = mcp.tokens.mint(
            RunContext("live-search", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        connection = McpConnection(f"http://127.0.0.1:{port}{MCP_PATH}", token)
        app = create_app_with_mcp(Settings(data_dir=tmp_path, port=port), provider, mcp)
        question = "Who won the most recent Formula 1 drivers' championship? Search the web."
        async with _serve(listener, app), asyncio.timeout(_LIVE_TIMEOUT_SECONDS):
            events: list[object] = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", question)], base_system_prompt(), connection, CLI_DEFAULT
                )
            ]
    return events, marked


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_a_chat_run_searches_the_web_with_max_web_search(tmp_path: Path) -> None:
    assert _CLAUDE is not None
    events, marked = asyncio.run(_live(tmp_path, Path(_CLAUDE)))
    searches = [event for event in events if isinstance(event, ToolCall)]
    assert searches
    assert {search.name for search in searches} == {"web_search"}
    arguments = json.loads(searches[0].arguments_json or "{}")
    assert isinstance(arguments.get("query"), str)
    assert marked and set(marked) == {"web_search"}
    assert "".join(event.text for event in events if isinstance(event, TextDelta)).strip()
    assert isinstance(events[-1], Done)
