"""Progress and silence watchdogs end to end (task 339).

A run that repeats the same failing tool call is nudged, told to ask the
owner, then stopped with the reason in Activity. A run with no output and
no tool working fails after the silence limit; an approval wait does not
count toward it. The scripted provider drives the silence cases.
"""

import asyncio
import json
import logging
import socket
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import pytest
import uvicorn
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.progress_watch import observed_result
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import run_execute
from maxd.api.app import create_app_with_mcp
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, Provider, StreamEvent, TextDelta
from maxd.providers.scripted import ScriptedProvider, load_script
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore
from maxd.store.activity import ActivityStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.mcp_client import mcp_http_client
from support.waits import HANG_GUARD_SECONDS

# Far beyond the hang guard: under a loaded full suite the run's own
# watchdog must not race the test's wait and end it as timed_out first
# (task 712).
_LIMITS = RunLimits(
    chat_seconds=3600,
    scheduled_seconds=3600,
    tidy_seconds=3600,
    text_job_seconds=3600,
    scheduled_concurrency=2,
    advance_retry_seconds=(0.0, 0.0, 0.0),
)


def _settings(tmp_path: Path) -> Settings:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    return settings


def _launcher(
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
        _LIMITS,
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


async def _finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


async def _until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not check():
            await asyncio.sleep(0.01)


def _terminal(settings: Settings, run_id: str) -> list[dict[str, object]]:
    events = RunStore(settings.database_path).list_events(run_id, 0)
    return [cast(dict[str, object], event.data) for event in events if event.type == "error"]


class _FailingTool:
    """One tool that always fails the same way, counting its executions."""

    def __init__(self) -> None:
        self.executions = 0

    async def call(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        self.executions += 1
        return ToolResult("no such element", True)

    def registry(self) -> ToolRegistry:
        spec = ToolSpec("fixture_click", "Click a fixture element.", {"type": "object"})
        return ToolRegistry(((spec, self.call),))


class _RepeatingProvider:
    """Calls the same failing tool five times, then tries to finish anyway."""

    def __init__(
        self, tokens: RunTokens, tool: _FailingTool, repeated: asyncio.Event | None = None
    ) -> None:
        self.tokens = tokens
        self.tool = tool
        self.results: list[ToolResult] = []
        self.repeated = repeated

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
        for _ in range(5):
            result = await registry.call(run, "fixture_click", {"ref": "e1"})
            self.results.append(observed_result(run, "fixture_click", {"ref": "e1"}, result, False))
        if self.repeated is not None:
            self.repeated.set()
        yield TextDelta("done anyway")
        yield Done()


def test_repeated_failing_calls_nudge_ask_and_stop_the_run(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Another test may leave the parent logger raised; capture below
    # must not depend on it (task 712).
    monkeypatch.setattr(logging.getLogger("maxd.agent"), "level", logging.ERROR)
    settings = _settings(tmp_path)
    tokens = RunTokens()
    tool = _FailingTool()
    provider = _RepeatingProvider(tokens, tool)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)

    async def scenario() -> str:
        # Wait on the provider's event and the launcher's own tasks, not
        # on polling the store: a sync read every 10 ms on the loop
        # starves the run it waits for under load (task 712).
        repeated = asyncio.Event()
        provider.repeated = repeated
        launcher = _launcher(settings, provider, tokens, broker)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "click it", None, ())
        assert run_id is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await repeated.wait()
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            # close gathers the stop finalization, so the terminal
            # event is durable before the assertions below read it.
            await launcher.close()
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "error"
        return run_id

    # The stop line's logger is progress_watch; naming run_execute here
    # left capture at the mercy of the root level other tests left
    # behind (task 712).
    with caplog.at_level("WARNING", logger="maxd.agent.tools.progress_watch"):
        run_id = asyncio.run(scenario())
    texts = [result.text for result in provider.results]
    assert "Progress check" not in texts[0] and "Progress check" not in texts[1]
    assert "Progress check" in texts[2] and "ask the owner" not in texts[2]
    assert "ask the owner" in texts[3]
    assert texts[4].splitlines()[-1].startswith("Stopped:")
    [terminal] = _terminal(settings, run_id)
    assert terminal["code"] == "no_progress"
    reason = cast(str, terminal["message"])
    assert reason.startswith("Stopped:") and "fixture_click" in reason
    [item] = ActivityStore(settings.database_path).list_items(10)
    assert item.state == "failed" and item.detail == reason
    [stop] = [row for row in caplog.records if row.message == "run_stopped_no_progress"]
    assert getattr(stop, "run_id", None) == run_id and getattr(stop, "reason", None) == reason


@asynccontextmanager
async def _serve(listener: socket.socket, settings: Settings, mcp: LocalMcp) -> AsyncGenerator[str]:
    provider = _RepeatingProvider(RunTokens(), _FailingTool())
    app = create_app_with_mcp(settings, provider, mcp)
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


def test_the_mcp_endpoint_appends_the_verdict_and_refuses_after_stop(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    tool = _FailingTool()
    tokens = RunTokens()
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    mcp = LocalMcp(browser, tool.registry(), tokens)
    run = RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
    token = tokens.mint(run)

    async def scenario() -> list[str]:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            async with (
                _serve(listener, settings, mcp) as endpoint,
                mcp_http_client(token) as http,
                streamable_http_client(endpoint, http_client=http) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                texts: list[str] = []
                for _ in range(6):
                    result = await session.call_tool("fixture_click", {"ref": "e1"})
                    assert result.is_error
                    texts.append(
                        "\n".join(
                            item.text
                            for item in result.content
                            if isinstance(item, types.TextContent)
                        )
                    )
                return texts

    texts = asyncio.run(scenario())
    assert "Progress check" in texts[2]
    assert "ask the owner" in texts[3]
    assert "Stopped:" in texts[4]
    # The sixth call is refused without executing the tool again.
    assert "Stopped:" in texts[5]
    assert tool.executions == 5


def _script(tmp_path: Path, steps: list[dict[str, object]]) -> Path:
    path = tmp_path / "script.json"
    _ = path.write_text(json.dumps({"turns": [steps]}), encoding="utf-8")
    return path


def test_a_silent_run_fails_after_the_silence_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_execute, "SILENCE_LIMIT_SECONDS", 0.2)
    settings = _settings(tmp_path)
    tokens = RunTokens()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))
    steps: list[dict[str, object]] = [
        {"type": "text", "text": "working"},
        {"type": "wait", "milliseconds": 30_000},
        {"type": "text", "text": "too late"},
    ]
    provider = ScriptedProvider(load_script(_script(tmp_path, steps)), gate, tokens)

    async def scenario() -> str:
        launcher = _launcher(settings, provider, tokens, broker)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "wait quietly", None, ())
        assert run_id is not None
        assert (await _finished(settings, run_id)).status == "error"
        await launcher.close()
        return run_id

    run_id = asyncio.run(scenario())
    [terminal] = _terminal(settings, run_id)
    assert terminal["code"] == "timed_out"
    assert "no output" in cast(str, terminal["message"])


def test_an_approval_wait_does_not_count_toward_silence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_execute, "SILENCE_LIMIT_SECONDS", 0.3)
    settings = _settings(tmp_path)
    tokens = RunTokens()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))
    steps: list[dict[str, object]] = [
        {
            "type": "approval",
            "label": "Send reply",
            "allowed_text": "sent",
            "denied_text": "not sent",
        }
    ]
    provider = ScriptedProvider(load_script(_script(tmp_path, steps)), gate, tokens)
    approvals = ApprovalStore(settings.database_path)

    async def scenario() -> str:
        launcher = _launcher(settings, provider, tokens, broker)
        conversations = ConversationStore(settings.database_path)
        chat = conversations.create_conversation("chat")
        conversations.update_conversation(chat.id, None, "ask_risky")
        run_id = launcher.interactive(chat.id, "send it", None, ())
        assert run_id is not None
        await _until(lambda: len(approvals.list(["pending"], 10)) == 1)
        # Longer than the silence limit: only the approval wait passes.
        await asyncio.sleep(0.7)
        [pending] = approvals.list(["pending"], 10)
        devices = DeviceTokenStore(settings.database_path)
        device_id = devices.device_id(devices.create_device_token("fixture phone"))
        assert device_id is not None
        assert broker.decide(pending.id, True, device_id, None) is not None
        assert (await _finished(settings, run_id)).status == "done"
        await launcher.close()
        return run_id

    run_id = asyncio.run(scenario())
    assert _terminal(settings, run_id) == []
