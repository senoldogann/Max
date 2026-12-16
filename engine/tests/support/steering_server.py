"""A real MCP tool server and a busy provider for owner-steering tests (task 340).

Shared by the steering tests and the reply-to steering test (task 641): the
provider holds its run until told, then makes two tool calls through the
real local MCP server, so an owner message queued meanwhile is steered in.
"""

import asyncio
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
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
from maxd.api import create_app_with_mcp
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta, ToolCall
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.mcp_client import mcp_http_client
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class SteeringProvider:
    """A busy run that waits, then makes two tool calls and replies.

    With ``parallel`` the two calls run at once on two sessions, so both
    tool boundaries race for the steering claim.
    """

    def __init__(self, parallel: bool = False) -> None:
        self.parallel = parallel
        self.started = asyncio.Event()
        self.call_tool = asyncio.Event()
        self.histories: list[list[str]] = []
        self.messages: list[list[ChatMessage]] = []
        self.tool_texts: list[list[str]] = []
        self.all_tool_texts: list[list[list[str]]] = []

    async def _call(self, mcp: McpConnection, call_id: str) -> list[str]:
        async with (
            mcp_http_client(mcp.token) as authorized,
            streamable_http_client(mcp.url, http_client=authorized) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            # As the CLI does: the call's id, which the stream named (review 529 r4, M1).
            result = await session.call_tool("echo", {}, meta={PROVIDER_CALL_ID_META: call_id})
        assert not result.is_error
        return [item.text for item in result.content if isinstance(item, types.TextContent)]

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        self.messages.append(list(messages))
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
        self.all_tool_texts.append(self.tool_texts)
        yield TextDelta("reply with X")
        yield Done()


class OverlapEcho:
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


async def echo(run: RunContext, arguments: JsonObject) -> ToolResult:
    return ToolResult("tool result", False)


@asynccontextmanager
async def serve(listener: socket.socket, app: FastAPI) -> AsyncGenerator[None]:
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


@asynccontextmanager
async def steering_client(
    tmp_path: Path, provider: SteeringProvider, handler: Handler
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
            serve(listener, app),
            asyncio.timeout(HANG_GUARD_SECONDS),
            httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{settings.port}",
                headers=headers,
                timeout=HANG_GUARD_SECONDS,
                trust_env=False,
            ) as client,
        ):
            yield client
