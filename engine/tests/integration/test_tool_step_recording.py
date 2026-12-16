"""Persisted tool steps, end to end through the MCP server and a run (task 548).

Two tool calls and one denied approval persist three ``tool_step``
events in order: the first call, the approval wait it did not need, and
the second call the owner refused. Web search is Max's own tool (task
351), so its step comes from the tool call, once, never from the stream.
"""

import asyncio
import json
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import httpx
import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.dispatch import dispatch_tool
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.refusal_recording import recording_refusals
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.untrusted import ignore_untrusted_content
from maxd.agent.tools.web_search import WebSearchTools
from maxd.api.run_execute import (
    RunPlan,
    RunToolAccess,
    execute_run,
    finish_existing_run,
    keep_event,
)
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.live.handoff import OwnerControl
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderPrompt,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.settings import Settings
from maxd.step_refused import StepRefusal, StepRefused
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.runs import EventPayload
from maxd.tool_steps import ToolStepEvent, note_step_refusal
from maxd.web.search import SearchHit
from maxd.web.search_backend import SearchError
from support.gates import FullAutoGate
from support.policy_fixture import PolicyFixture
from support.progress_fixture import make_launcher, make_settings
from support.run_stop import entered
from support.waits import HANG_GUARD_SECONDS


def test_two_calls_and_a_denied_approval_persist_three_steps_in_order(tmp_path: Path) -> None:
    fixture = PolicyFixture(tmp_path, 30)
    fixture.set_policy("web_browsing", "ask")
    run = fixture.run("full_auto")
    store = RunStore(fixture.settings.database_path)

    def sink(step: ToolStepEvent) -> None:
        store.append_event(run.run_id, step)

    run.activity.step_sink = sink

    async def goals(_run: RunContext, _arguments: JsonObject) -> ToolResult:
        return ToolResult("no goals yet", False)

    async def navigate(calling: RunContext, arguments: JsonObject) -> ToolResult:
        url = str(arguments["url"])
        decision = await fixture.gate.check(
            calling, "browser_navigate", ToolTarget(url, "navigate")
        )
        if refusal := decision.refusal("Max did not allow navigation."):
            return ToolResult(refusal, True)
        return ToolResult("opened", False)

    registry = ToolRegistry(
        (
            (ToolSpec("goal_list", "List goals.", {"type": "object"}), goals),
            (ToolSpec("browser_navigate", "Open a page.", {"type": "object"}), navigate),
        )
    )
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    mcp = LocalMcp(browser, registry, fixture.tokens)
    headers = {
        "Authorization": f"Bearer {fixture.token_for(run)}",
        "Accept": "application/json, text/event-stream",
    }

    async def call(client: httpx.AsyncClient, name: str, arguments: JsonObject) -> None:
        answer = await client.post(
            MCP_PATH,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            headers=headers,
        )
        assert answer.status_code == 200

    async def scenario() -> None:
        async with (
            mcp.sessions.run(),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=mcp), base_url="http://127.0.0.1"
            ) as client,
        ):
            await call(client, "goal_list", {})
            opening = asyncio.create_task(
                call(client, "browser_navigate", {"url": "https://example.com/private?x=secret"})
            )
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not (pending := fixture.store.list(["pending"], 10)):
                    await asyncio.sleep(0.01)
            [card] = pending
            assert fixture.broker.decide(card.id, False, fixture.device_id, None) is not None
            await opening

    asyncio.run(scenario())

    events = store.list_events(run.run_id, 0)
    assert [event.type for event in events] == [
        "tool_step",
        "approval_requested",
        "approval_resolved",
        "tool_step",
        "tool_step",
    ]
    steps = [event.data for event in events if event.type == "tool_step"]
    assert [(step["kind"], step["tool"], step["outcome"], step["reason"]) for step in steps] == [
        ("goal_read", "goal_list", "ok", None),
        ("approval_ask", "browser_navigate", "denied", "owner_denied"),
        ("page_open", "browser_navigate", "denied", "owner_denied"),
    ]
    assert [step["target"] for step in steps] == [None, "example.com", "example.com"]
    assert all(step["agent"] == 0 and step["depth"] == 0 for step in steps)
    assert all(isinstance(step["duration_ms"], int) for step in steps)
    assert all(step["counts"] == {} for step in steps)
    assert "secret" not in str(steps)


class _NoHits:
    def address(self, query: str) -> str:
        return "https://lite.duckduckgo.com/lite/?q=x"

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        return ()


class _SearchProvider:
    """A provider whose only tool call is Max's web_search, dispatched as the MCP server does."""

    def __init__(self, tokens: RunTokens) -> None:
        self.tokens = tokens
        self.sink_wired = False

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
        self.sink_wired = run.activity.step_sink is not None
        arguments: JsonObject = {"query": "a secret search"}
        yield ToolCall("call-9", "web_search", json.dumps(arguments))
        registry = WebSearchTools(FullAutoGate(), _NoHits(), ignore_untrusted_content).registry()
        await dispatch_tool(run, registry, "web_search", arguments, OwnerControl())
        yield TextDelta("Found it.")
        yield Done()


def test_a_web_search_records_one_step_from_the_tool_not_the_stream(tmp_path: Path) -> None:
    """Task 351: run execution built a second, ``unknown`` step from the stream's
    ``web_search`` call; now the tool's own dispatch records the only one."""
    settings = Settings(data_dir=tmp_path)
    conversations = ConversationStore(settings.database_path)
    chat = conversations.create_conversation("search")
    record = enqueue(
        settings.database_path, MessageRun(chat.id, "search", "scripted", "full_auto", None)
    )
    assert record is not None
    tokens = RunTokens()
    provider = _SearchProvider(tokens)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 30)
    plan = RunPlan(
        prompt=lambda: ProviderPrompt([ChatMessage("user", "search")], "system"),
        access=RunToolAccess("http://127.0.0.1:9/mcp", tokens),
        keep=keep_event,
        choice=settings.claude_choice,
    )

    asyncio.run(
        execute_run(settings, provider, broker, record, plan, None, None, True, finish_existing_run)
    )

    assert provider.sink_wired
    events = RunStore(settings.database_path).list_events(record.id, 0)
    assert [event.type for event in events] == ["tool_call", "tool_step", "text_delta", "done"]
    step = events[1].data
    assert (step["kind"], step["tool"], step["outcome"]) == ("web_search", "web_search", "ok")
    assert step["target"] is None
    assert "error_code" not in step
    assert "secret" not in str(step)


class _HeldProvider:
    def __init__(self) -> None:
        self.tokens = RunTokens()
        self.ready = asyncio.Future[RunContext]()
        self.finish = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        yield TextDelta("reply")
        self.ready.set_result(run)
        await self.finish.wait()
        yield Done()


class _HeldStep:
    """Hold only the first tool write. A synchronous writer must fail, not deadlock."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.entered = asyncio.Event()
        self.release = threading.Event()
        self.writers: list[int] = []
        loop = asyncio.get_running_loop()
        main = threading.get_ident()
        original = RunStore.append_event

        def write(store: RunStore, run_id: str, event: EventPayload) -> int:
            if isinstance(event, (ToolStepEvent, StepRefused)):
                self.writers.append(threading.get_ident())
                if len(self.writers) == 1:
                    loop.call_soon_threadsafe(self.entered.set)
                    if threading.get_ident() != main:
                        assert self.release.wait(HANG_GUARD_SECONDS)
            return original(store, run_id, event)

        monkeypatch.setattr(RunStore, "append_event", write)


type RefusalPath = Literal["none", "dispatch", "registry"]


async def _call(run: RunContext, store: RunStore, agent: int, path: RefusalPath) -> ToolResult:
    async def goals(_run: RunContext, _arguments: JsonObject) -> ToolResult:
        assert path != "dispatch"
        if path == "registry":
            note_step_refusal("hard_denied")
            return ToolResult("blocked", True, refusal=StepRefusal("hard_denied"))
        return ToolResult("none", False)

    def record(run_id: str, event: StepRefused) -> None:
        store.append_event(run_id, event)

    run.activity.note_call_agent(
        str(agent), agent, 1, "other" if path == "dispatch" else "max-worker"
    )
    registry = ToolRegistry([(ToolSpec("goal_list", "", {"type": "object"}), goals)])
    return await dispatch_tool(
        run,
        recording_refusals(registry, record),
        "goal_list",
        {},
        OwnerControl(),
        str(agent),
    )


@pytest.mark.parametrize("stop", [False, True])
@pytest.mark.parametrize("path", ["none", "dispatch", "registry"])
def test_two_request_writes_drain_before_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: bool, path: RefusalPath
) -> None:
    """Task 752 audit: dispatch blocked the loop on a busy SQLite writer.
    MCP requests are not the run task. Killing one request cannot let the
    second pass its write, or the run's Stop or Done pass either write.
    """

    async def scenario() -> None:
        settings = make_settings(tmp_path)
        provider = _HeldProvider()
        held = _HeldStep(monkeypatch)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
        draining = asyncio.Event()
        launcher = make_launcher(settings, provider, provider.tokens, broker)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None)
            assert run_id is not None
            run = await provider.ready
            close = run.activity.step_writes.close

            async def close_writes() -> None:
                draining.set()
                await close()

            monkeypatch.setattr(run.activity.step_writes, "close", close_writes)
            store = RunStore(settings.database_path)
            task = next(iter(launcher.tasks))
            first = asyncio.create_task(_call(run, store, 1, path))
            await held.entered.wait()
            assert threading.get_ident() not in held.writers
            second = asyncio.create_task(_call(run, store, 2, "none"))
            await entered()
            first.cancel()
            stopping = asyncio.create_task(launcher.stop(run_id, reason="owner")) if stop else None
            if not stop:
                provider.finish.set()
            await draining.wait()
            await entered()
            first.cancel()
            assert not task.done() and not second.done()
            assert len(held.writers) == 1
            # A request already holding the context cannot register a new
            # write once the run closes, even while the database is busy.
            await _call(run, store, 3, "none")
            held.release.set()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert not (await second).is_error
            if stopping is not None:
                assert await stopping == "stopped"
            else:
                await task
            events = store.list_events(run_id, 0)
            assert [e.type for e in events] == [
                "text_delta",
                *(["step_refused"] if path != "none" else []),
                "tool_step",
                "tool_step",
                "error" if stop else "done",
            ]
            steps = [e.data for e in events if e.type == "tool_step"]
            assert [step["agent"] for step in steps] == [1, 2]
            if path != "none":
                assert (steps[0]["outcome"], steps[0]["reason"]) == ("denied", "hard_denied")
        finally:
            held.release.set()
            await launcher.close()

    asyncio.run(asyncio.wait_for(scenario(), HANG_GUARD_SECONDS))


class _FailingSearchBackend:
    def address(self, query: str) -> str:
        return "https://search.example/?q=private"

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        del query
        raise SearchError(
            "The search engine answered HTTP 202, so there are no results.", "bot_check"
        )


def test_a_failed_web_search_records_its_error_code_on_the_step_and_diagnostics(
    tmp_path: Path,
) -> None:
    fixture = PolicyFixture(tmp_path, 30)
    run = fixture.run("full_auto")
    store = RunStore(fixture.settings.database_path)

    def sink(step: ToolStepEvent) -> None:
        store.append_event(run.run_id, step)

    run.activity.step_sink = sink
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    registry = WebSearchTools(
        FullAutoGate(), _FailingSearchBackend(), ignore_untrusted_content
    ).registry()
    query = "owner private search query"
    try:
        result = asyncio.run(
            dispatch_tool(run, registry, "web_search", {"query": query}, OwnerControl())
        )
    finally:
        set_sink(None)
    assert result.is_error
    assert result.error_code == "bot_check"
    events = store.list_events(run.run_id, 0)
    [event] = [item for item in events if item.type == "tool_step"]
    step = event.data
    assert (step["outcome"], step["reason"], step["error_code"]) == (
        "failed",
        "tool_error",
        "bot_check",
    )
    lines = [json.loads(line) for line in (log_dir / SINK_FILE_NAME).read_text().splitlines()]
    tool_lines = [line for line in lines if line["kind"] == "tool_step"]
    assert [(line["tool"], line["outcome"], line["code"]) for line in tool_lines] == [
        ("web_search", "error", "bot_check")
    ]
    assert query not in str(step)
    assert query not in str(tool_lines)
