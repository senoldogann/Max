"""Persisted tool steps, end to end through the MCP server and a run (task 548).

Two tool calls and one denied approval persist three ``tool_step``
events in order: the first call, the approval wait it did not need, and
the second call the owner refused. Web search is Max's own tool (task
351), so its step comes from the tool call, once, never from the stream.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.dispatch import dispatch_tool
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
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
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.tool_steps import ToolStepEvent
from maxd.web.search import SearchHit
from support.gates import FullAutoGate
from support.policy_fixture import PolicyFixture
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
    assert "secret" not in str(step)
