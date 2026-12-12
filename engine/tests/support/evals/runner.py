"""The live tool-case runner: one case, one real provider run, the first tool call kept.

Max's real tool specs are served on a loopback MCP endpoint whose handlers execute
nothing, the case's conversation goes to the provider with the fixed system prompt
(:mod:`support.evals.surface`), and the run is closed at its first tool call. That
call is what :func:`support.evals.tool_cases.score` judges. Only a provider that
serves Max's tools can be evaluated: claude-subscription today.
"""

import asyncio
import os
import shutil
import socket
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager, nullcontext
from pathlib import Path
from typing import cast

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Route

from maxd.agent.prompt import base_system_prompt, current_time_line, with_current_time
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.providers.base import ChatMessage, McpConnection, Provider, StreamEvent, ToolCall
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from support.evals.surface import FIXED_MOMENT, FIXED_ZONE, fixed_system_prompt, served_tools
from support.evals.tool_cases import ToolCase
from support.waits import HANG_GUARD_SECONDS

#: How long one case may run before it counts as a hang. A first tool call comes
#: within one model turn; this only guards against a stuck process.
CASE_TIMEOUT_SECONDS = 180.0
#: What every tool answers during an eval: the call is observed, never run.
NOT_EXECUTED = "Eval run: tools are not executed."


async def _not_executed(run: RunContext, arguments: JsonObject) -> ToolResult:
    return ToolResult(NOT_EXECUTED, True)


def inert_registry(specs: Sequence[ToolSpec]) -> ToolRegistry:
    """``specs`` as served, each handler replaced by one that executes nothing."""
    return ToolRegistry([(spec, _not_executed) for spec in specs])


def eval_provider(environ: dict[str, str], cwd: Path) -> Provider | str:
    """The configured provider when it can be evaluated, else why it cannot."""
    settings = Settings.from_env(environ)
    if settings.provider != "claude-subscription":
        return f"MAX_PROVIDER={settings.provider} serves no Max tools"
    found = environ.get("MAX_CLAUDE_PATH") or shutil.which("claude")
    if found is None or not Path(found).is_file():
        return "the Claude Code CLI is not installed (set MAX_CLAUDE_PATH or put claude on PATH)"
    return ClaudeSubscriptionProvider(executable=Path(found), cwd=cwd)


def case_history(case: ToolCase) -> list[ChatMessage]:
    """The case's conversation as a run sends it: the latest turn carries the fixed time."""
    return with_current_time(list(case.history), current_time_line(FIXED_MOMENT, FIXED_ZONE))


@asynccontextmanager
async def _served(listener: socket.socket, mcp: LocalMcp) -> AsyncGenerator[None]:
    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        async with mcp.sessions.run():
            yield

    app = Starlette(routes=[Route(MCP_PATH, endpoint=mcp)], lifespan=lifespan)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("the eval MCP server did not start")
                await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


async def _first_call(events: AsyncIterator[StreamEvent]) -> tuple[ToolCall, ...]:
    """The stream's first tool call, read until it arrives or the run ends."""
    cleanup: AbstractAsyncContextManager[AsyncIterator[StreamEvent]] = (
        aclosing(cast(AsyncGenerator[StreamEvent], events))
        if isinstance(events, AsyncGenerator)
        else nullcontext(events)
    )
    async with cleanup as stream:
        async for event in stream:
            if isinstance(event, ToolCall):
                return (event,)
    return ()


async def run_case(provider: Provider, case: ToolCase, scratch: Path) -> tuple[ToolCall, ...]:
    """Send ``case`` to ``provider`` and return its first tool call (empty for none).

    The run is closed as soon as the call arrives, and the call is never executed.
    """
    browser = BrowserService(
        BrowserConfig(scratch / "profile", scratch / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    mcp = LocalMcp(browser, inert_registry(served_tools()), RunTokens())
    system = fixed_system_prompt(base_system_prompt("claude-subscription"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}{MCP_PATH}"
        token = mcp.tokens.mint(RunContext(f"eval-{case.id}", "full_auto", None))
        connection = McpConnection(url, token, web_search=True)
        async with _served(listener, mcp), asyncio.timeout(CASE_TIMEOUT_SECONDS):
            events = provider.stream(case_history(case), system, connection)
            return await _first_call(events)


def live_environment() -> dict[str, str]:
    """The process environment, as the provider selection reads it."""
    return dict(os.environ)
