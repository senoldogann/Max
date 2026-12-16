"""Shared harness for the progress watchdog integration tests (tasks 339, 381)."""

import asyncio
import socket
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import uvicorn

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.api.app import create_app_with_mcp
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, Provider, StreamEvent
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import Run, RunStore
from support.waits import HANG_GUARD_SECONDS

# Far beyond the hang guard: under a loaded full suite the run's own
# watchdog must not race the test's wait and end it as timed_out first
# (task 712).
RUN_LIMITS = RunLimits(
    chat_seconds=3600,
    scheduled_seconds=3600,
    tidy_seconds=3600,
    text_job_seconds=3600,
    scheduled_concurrency=2,
    advance_retry_seconds=(0.0, 0.0, 0.0),
)


def make_settings(tmp_path: Path) -> Settings:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    return settings


def make_launcher(
    settings: Settings, provider: Provider, tokens: RunTokens, broker: ApprovalBroker
) -> RunLauncher:
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            tokens,
        ),
        broker,
        RUN_LIMITS,
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


async def finished_run(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


async def until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not check():
            await asyncio.sleep(0.01)


def terminal_events(settings: Settings, run_id: str) -> list[dict[str, object]]:
    events = RunStore(settings.database_path).list_events(run_id, 0)
    return [cast(dict[str, object], event.data) for event in events if event.type == "error"]


def fenced_view(body: str, index: int) -> str:
    """A browser view as the adapter renders it, fresh nonce included."""
    nonce = f"{index:016x}"
    return (
        f'<web_content nonce="{nonce}" url="https://example.test/short">\n'
        f"# viewport 1280x800, scroll 0,2400\n{body}\n"
        f'</web_content nonce="{nonce}">'
    )


class _IdleProvider:
    """The provider an MCP-only test serves beside the endpoint; unused."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, mcp, choice
        yield Done()


@asynccontextmanager
async def serve_mcp(
    listener: socket.socket, settings: Settings, mcp: LocalMcp
) -> AsyncGenerator[str]:
    app = create_app_with_mcp(settings, _IdleProvider(), mcp)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                await asyncio.sleep(0.01)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}{MCP_PATH}"
    finally:
        server.should_exit = True
        await task
