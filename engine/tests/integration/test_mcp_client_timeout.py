"""A tool slower than httpx's default read timeout still answers through the test MCP client.

Task 277: under heavy load the first ``browser_navigate`` (which launches
Chromium) took longer than 5 s, and the MCP client in the tests failed with
``httpx.ReadTimeout``. A ``tools/call`` answer is a response the server keeps
open while the tool runs; a bare ``httpx.AsyncClient`` gives up reading after
5 s. This test makes the tool slow on purpose (an injected sleep, no CPU load)
so the client's read timeout, not the machine, decides the outcome.
"""

import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import create_app_with_mcp
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from support.mcp_client import MCP_CLIENT_TIMEOUT, mcp_http_client
from support.waits import HANG_GUARD_SECONDS


def _bare_read_timeout() -> float:
    """What a bare ``httpx.AsyncClient`` waits between reads (5 s in httpx today).

    ``trust_env=False`` only keeps the environment's proxy settings out of
    the construction (Task 300: a ``NO_PROXY`` with a ``::1`` entry makes
    httpx raise ``InvalidURL`` before any request); the timeout defaults
    being measured are the same either way.
    """
    read = httpx.Timeout(httpx.AsyncClient(trust_env=False).timeout).read
    assert read is not None
    return read


async def _slow(run: RunContext, arguments: JsonObject) -> ToolResult:
    await asyncio.sleep(_bare_read_timeout() + 1)
    return ToolResult("slow answer", False)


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


async def _call_slow_tool(tmp_path: Path) -> types.CallToolResult:
    registry = ToolRegistry(((ToolSpec("slow", "Answer late.", {"type": "object"}), _slow),))
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    mcp = LocalMcp(browser, registry, RunTokens())
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
        provider = ClaudeSubscriptionProvider(Path("never-started"), tmp_path)
        token = mcp.tokens.mint(
            RunContext("slow", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        async with (
            _serve(listener, create_app_with_mcp(settings, provider, mcp)),
            asyncio.timeout(HANG_GUARD_SECONDS),
            mcp_http_client(token) as client,
            streamable_http_client(
                f"http://127.0.0.1:{settings.port}{MCP_PATH}", http_client=client
            ) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            return await session.call_tool("slow", {})


def test_a_tool_slower_than_the_bare_read_timeout_still_answers(tmp_path: Path) -> None:
    assert MCP_CLIENT_TIMEOUT.read is not None
    assert MCP_CLIENT_TIMEOUT.read > _bare_read_timeout() + 1
    result = asyncio.run(_call_slow_tool(tmp_path))
    assert not result.isError
    assert [item.text for item in result.content if isinstance(item, types.TextContent)] == [
        "slow answer"
    ]
