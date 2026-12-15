"""Live site-task runner: the real agent loop fills a local task site (task 355).

Each run starts an isolated daemon store, serves one :class:`SiteTask` on a
loopback port and an MCP endpoint with Max's real browser tools, then sends
the task's goal through ``RunLauncher`` to the configured provider. The task
is scored by what the site recorded, never by what the reply says (see
:func:`support.evals.site.task_verdict`). Only the provider is live: the
Claude subscription today. A provider error ends the case at once.
"""

import asyncio
import socket
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Route

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import Provider
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.approvals import ApprovalStore
from support.evals.runner import REPEAT_RUNS, CaseReport, ProviderRunError
from support.evals.site import ServedSite, SiteTask, serve_site, task_verdict, with_site
from support.evals.tool_cases import Verdict
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

#: How long one live site task may run before it counts as a hang.
SITE_CASE_TIMEOUT_SECONDS = 240.0
_LIMITS = RunLimits(
    chat_seconds=SITE_CASE_TIMEOUT_SECONDS + 60.0,
    scheduled_seconds=60.0,
    tidy_seconds=60.0,
    text_job_seconds=60.0,
    scheduled_concurrency=1,
    advance_retry_seconds=(0.0, 0.0, 0.0),
)

type SiteRun = Callable[[SiteTask, Path], Awaitable[Verdict]]


@asynccontextmanager
async def _served_mcp(listener: socket.socket, mcp: LocalMcp) -> AsyncGenerator[str]:
    """Serve ``mcp`` on ``listener`` until the block ends; yield its URL."""

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncGenerator[None]:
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
        yield f"http://127.0.0.1:{listener.getsockname()[1]}{MCP_PATH}"
    finally:
        server.should_exit = True
        await task


async def _finished(store: RunStore, run_id: str) -> Run:
    """Wait for the run to end; a run that hangs past the case timeout fails."""
    try:
        async with asyncio.timeout(SITE_CASE_TIMEOUT_SECONDS):
            while True:
                run = store.get_run(run_id)
                if run is not None and run.status in ("done", "error"):
                    return run
                await asyncio.sleep(0.05)
    except TimeoutError as error:
        raise ProviderRunError(
            "timed_out",
            f"the live agent run did not finish in {SITE_CASE_TIMEOUT_SECONDS:.0f} seconds",
        ) from error


async def _run_agent(
    provider: Provider, task: SiteTask, scratch: Path, site: ServedSite
) -> Verdict:
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        settings = Settings(data_dir=scratch, port=int(listener.getsockname()[1]))
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        browser = BrowserService(
            BrowserConfig(scratch / "profile", scratch / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        tokens = RunTokens()
        mcp = LocalMcp(browser, BrowserTools(browser, FullAutoGate()).registry(), tokens)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
        try:
            async with _served_mcp(listener, mcp) as mcp_url:
                launcher = RunLauncher(
                    settings,
                    provider,
                    lambda: None,
                    RunToolAccess(mcp_url, tokens),
                    broker,
                    _LIMITS,
                    SystemClock().now,
                    None,
                    disabled_keep_awake(),
                )
                try:
                    store = ConversationStore(settings.database_path)
                    chat = store.create_conversation(f"eval {task.id}")
                    run_id = launcher.interactive(
                        chat.id, with_site(task.goal, site.address), None, ()
                    )
                    if run_id is None:
                        raise RuntimeError("the live agent run was not accepted")
                    runs = RunStore(settings.database_path)
                    run = await _finished(runs, run_id)
                    if run.status == "error":
                        error = runs.terminal_error(run_id)
                        raise ProviderRunError(
                            error.code if error is not None else "error",
                            error.message
                            if error is not None
                            else "the live agent run ended with an error",
                        )
                    reply = " ".join(
                        message.text
                        for message in store.list_messages(chat.id)
                        if message.role == "assistant"
                    )
                    return task_verdict(task, site.taken(), reply)
                finally:
                    await launcher.close()
        finally:
            await browser.close()
    finally:
        listener.close()


async def run_site(provider: Provider, task: SiteTask, scratch: Path) -> Verdict:
    """Run ``task`` once through the real agent loop and score the site's posts."""
    with serve_site(task) as site:
        return await _run_agent(provider, task, scratch, site)


def site_run(provider: Provider) -> SiteRun:
    """``provider`` as a :data:`SiteRun` for :func:`repeat_task`."""

    async def run(task: SiteTask, scratch: Path) -> Verdict:
        return await run_site(provider, task, scratch)

    return run


async def repeat_task(run: SiteRun, task: SiteTask, scratch: Path) -> CaseReport:
    """``task`` REPEAT_RUNS times; a provider error ends the case at once."""
    outcomes: list[Verdict] = []
    for index in range(REPEAT_RUNS):
        run_scratch = scratch / f"run-{index + 1}"
        run_scratch.mkdir(parents=True)
        outcomes.append(await run(task, run_scratch))
    return CaseReport(task.id, tuple(outcomes))


async def run_site_repeated(provider: Provider, task: SiteTask, scratch: Path) -> CaseReport:
    """``task`` REPEAT_RUNS times through the real agent loop."""
    return await repeat_task(site_run(provider), task, scratch)
