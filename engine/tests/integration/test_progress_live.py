"""Live: a long page read by scrolling must not trip the progress watchdog.

Marked ``live``; skipped where ``claude`` is not installed, and without
``MAX_RUN_LIVE=1`` so a plain ``uv run pytest`` never spends the owner's
subscription (the same gate as the live test in ``test_local_mcp``). The
lead runs it on the Mac with::

    MAX_RUN_LIVE=1 uv run pytest -m live tests/integration/test_progress_live.py

Found in the task 339 round-2 review: the cycle pattern compared only
call signatures, so browser_act(scroll) alternating with browser_look at
each new screen escalated nudge -> ask -> stop. This drives the real
Claude CLI through the real run launcher, MCP endpoint and browser tools
against a local page long enough to need several scroll-and-look rounds,
and asserts the run finishes with the fact from the last screen and no
tool result ever carried a progress check.

Limits: only the browser tools are served (no desktop, goals or memory
tools), the gate allows everything, web search is off, and the prompt
asks for scroll-and-look rounds without browser_find; a model that
scrolls further per step needs fewer rounds, which the assertions allow.
"""

import asyncio
import os
import shutil
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi.responses import HTMLResponse

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools import mcp_server
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.api.app import create_app_with_mcp
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_CLAUDE = shutil.which("claude")
_FACT = "ZEPHYR-4173"
_LIMITS = RunLimits(
    chat_seconds=600,
    scheduled_seconds=600,
    tidy_seconds=60,
    text_job_seconds=60,
    scheduled_concurrency=2,
    advance_retry_seconds=(0.0, 0.0, 0.0),
)


def _long_page() -> str:
    sections = "".join(
        f'<section style="height:120vh"><h2>Section {index}</h2>'
        f"<p>Filler for section {index}. The harbour code is not here; "
        "keep scrolling to the last section.</p></section>"
        for index in range(1, 7)
    )
    return (
        "<!doctype html><title>Long page</title><h1>A long page</h1>"
        f"{sections}"
        '<section style="height:120vh"><h2>Last section</h2>'
        f"<p>The harbour code is {_FACT}.</p></section>"
    )


@asynccontextmanager
async def _serve(
    listener: socket.socket, settings: Settings, mcp: LocalMcp, executable: Path
) -> AsyncGenerator[str]:
    provider = ClaudeSubscriptionProvider(executable, settings.data_dir)
    app = create_app_with_mcp(settings, provider, mcp)

    @app.get("/long")
    async def long_page() -> HTMLResponse:
        return HTMLResponse(_long_page())

    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                await asyncio.sleep(0.01)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        await task


async def _finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(660):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.05)


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_scrolling_a_long_page_finishes_without_a_progress_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.environ.get("MAX_RUN_LIVE") != "1":
        pytest.skip("set MAX_RUN_LIVE=1 to run the real Claude model")
    assert _CLAUDE is not None
    results: list[str] = []
    original = mcp_server.observed_result

    def recording(
        run: RunContext, name: str, arguments: JsonObject, result: ToolResult
    ) -> ToolResult:
        judged = original(run, name, arguments, result)
        results.append(judged.text)
        return judged

    monkeypatch.setattr(mcp_server, "observed_result", recording)
    asyncio.run(_scenario(tmp_path, Path(_CLAUDE), results))


async def _scenario(tmp_path: Path, executable: Path, results: list[str]) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        await _run(tmp_path, executable, results, listener)


async def _run(
    tmp_path: Path, executable: Path, results: list[str], listener: socket.socket
) -> None:
    settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    tokens = RunTokens()
    mcp = LocalMcp(browser, BrowserTools(browser, FullAutoGate()).registry(), tokens)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    provider = ClaudeSubscriptionProvider(executable, tmp_path)
    async with _serve(listener, settings, mcp, executable) as site:
        launcher = RunLauncher(
            settings,
            provider,
            lambda: None,
            RunToolAccess(
                site + MCP_PATH,
                tokens,
                web_search=False,
                policy=PolicyStore(settings.database_path),
            ),
            broker,
            _LIMITS,
            SystemClock().now,
            None,
            disabled_keep_awake(),
        )
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        prompt = (
            f"Open {site}/long with browser_navigate. The page is long. "
            "Scroll down about one screen at a time with browser_act "
            "(a scroll step of about 800 pixels), then read the new "
            "screen with browser_look, and repeat until you reach the "
            "last section. Do not use browser_find. The last section "
            "gives a harbour code; reply with that code."
        )
        run_id = launcher.interactive(chat.id, prompt, None, ())
        assert run_id is not None
        run = await _finished(settings, run_id)
        await launcher.close()
    await browser.close()
    assert run.status == "done"
    replies = [
        message.text
        for message in ConversationStore(settings.database_path).list_messages(chat.id)
        if message.role == "assistant"
    ]
    assert _FACT in " ".join(replies).upper()
    assert results, "the run made no tool calls"
    assert all("Progress check" not in text for text in results)
