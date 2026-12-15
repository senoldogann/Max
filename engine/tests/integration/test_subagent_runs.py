"""Sub-agent runs end to end: the gate, the steps and the reply (task 547).

The recorded Claude Code 2.1.347 stream (``claude_subagent.jsonl``) is replayed through
the real parser, run execution and Max's MCP server. Where the recording shows the
sub-agent's MCP call, the replay makes that call the way the CLI did: the run's bearer
token, and the call's ``tool_use`` id in ``_meta`` under ``claudecode/toolUseId``. The
recorded tool result text stays as recorded; what the test reads is what Max stored.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api.run_execute import (
    RunPlan,
    RunToolAccess,
    execute_run,
    finish_existing_run,
    keep_event,
)
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, McpConnection, ProviderEvent, ProviderPrompt
from maxd.providers.claude_cli.parse import ReplyStream
from maxd.store import ConversationStore, RunStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.runs import RunEvent
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

FIXTURE = Path(__file__).parents[1] / "unit" / "providers" / "fixtures" / "claude_subagent.jsonl"
MAIN_REPLY = 'The page title is "Example Domain."'


def sub_agent_mcp_call(raw: str) -> tuple[str, str, JsonObject] | None:
    """The (call id, Max tool, arguments) of a sub-agent line's MCP call, if it has one."""
    line = json.loads(raw)
    if line.get("type") != "assistant" or line.get("parent_tool_use_id") is None:
        return None
    for block in line["message"]["content"]:
        if block.get("type") == "tool_use" and block["name"].startswith("mcp__max__"):
            return block["id"], block["name"].removeprefix("mcp__max__"), block["input"]
    return None


class ReplayProvider:
    """Replays the recording; at the sub-agent's MCP call it calls Max as the CLI did.

    The recording was made before Max defined ``max-worker``, so its type is
    ``general-purpose``. ``agent_type`` rewrites it for the happy path (the one type
    Max allows); ``None`` keeps the recording's foreign type for the refusal test.
    """

    def __init__(self, mcp: LocalMcp, agent_type: str | None) -> None:
        self.mcp = mcp
        self.agent_type = agent_type
        self.call_errors: list[bool] = []

    def _kind(self, raw: str) -> str:
        if self.agent_type is None:
            return raw
        return raw.replace(
            '"subagent_type": "general-purpose"', f'"subagent_type": "{self.agent_type}"'
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        del messages, system_prompt, choice
        assert mcp is not None and mcp.sub_agents
        parser = ReplyStream()
        transport = httpx.ASGITransport(app=self.mcp)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            for raw in FIXTURE.read_text(encoding="utf-8").splitlines():
                raw = self._kind(raw)
                for event in parser.parse(raw):
                    yield event
                call = sub_agent_mcp_call(raw)
                if call is not None:
                    self.call_errors.append(await self._call(client, mcp.token, *call))

    async def _call(
        self, client: httpx.AsyncClient, token: str, call_id: str, name: str, args: JsonObject
    ) -> bool:
        answer = await client.post(
            MCP_PATH,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": args,
                    "_meta": {"progressToken": 2, PROVIDER_CALL_ID_META: call_id},
                },
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert answer.status_code == 200
        return bool(answer.json()["result"]["isError"])


def gated_navigate(fixture: PolicyFixture) -> ToolRegistry:
    async def navigate(calling: RunContext, arguments: JsonObject) -> ToolResult:
        url = str(arguments["url"])
        decision = await fixture.gate.check(
            calling, "browser_navigate", ToolTarget(url, "navigate")
        )
        if refusal := decision.refusal("Max did not allow navigation."):
            return ToolResult(refusal, True)
        return ToolResult("opened", False)

    spec = ToolSpec("browser_navigate", "Open a page.", {"type": "object"})
    return ToolRegistry(((spec, navigate),))


def run_replay(
    tmp_path: Path, allow: bool, agent_type: str | None = "max-worker"
) -> tuple[list[RunEvent], str, list[bool]]:
    """One chat run on the replay, the owner deciding the sub-agent's approval card.

    ``agent_type`` is the type the replay names for the sub-agent; the foreign one
    never reaches the gate (found in review 529 r2).
    """
    fixture = PolicyFixture(tmp_path, 30)
    fixture.set_policy("web_browsing", "ask")
    settings = fixture.settings
    chat = ConversationStore(settings.database_path).create_conversation("sub-agents")
    record = enqueue(
        settings.database_path,
        MessageRun(chat.id, "title?", "claude-subscription", "full_auto", None),
    )
    assert record is not None
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    mcp = LocalMcp(browser, gated_navigate(fixture), fixture.tokens)
    provider = ReplayProvider(mcp, agent_type)
    plan = RunPlan(
        prompt=lambda: ProviderPrompt([ChatMessage("user", "title?")], "system"),
        access=RunToolAccess("http://127.0.0.1:9/mcp", fixture.tokens, sub_agents=True),
        keep=keep_event,
        choice=settings.claude_choice,
    )

    async def decide() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not (pending := fixture.store.list(["pending"], 10)):
                await asyncio.sleep(0.01)
        [card] = pending
        assert fixture.broker.decide(card.id, allow, fixture.device_id, None) is not None

    async def scenario() -> None:
        async with mcp.sessions.run(), asyncio.timeout(HANG_GUARD_SECONDS):
            owner = asyncio.create_task(decide()) if agent_type == "max-worker" else None
            await execute_run(
                settings,
                provider,
                fixture.broker,
                record,
                plan,
                None,
                None,
                True,
                finish_existing_run,
            )
            if owner is not None:
                await owner

    asyncio.run(scenario())
    events = RunStore(settings.database_path).list_events(record.id, 0)
    messages = ConversationStore(settings.database_path).list_messages(chat.id)
    replies = [message.text for message in messages if message.role == "assistant"]
    assert len(replies) == 1
    return events, replies[0], provider.call_errors


def steps(events: list[RunEvent]) -> list[tuple[object, ...]]:
    return [
        (e.data["kind"], e.data["outcome"], e.data["agent"], e.data["depth"])
        for e in events
        if e.type == "tool_step"
    ]


def test_a_sub_agent_call_asks_the_gate_records_agent_one_and_keeps_the_reply_main(
    tmp_path: Path,
) -> None:
    events, reply, call_errors = run_replay(tmp_path, allow=True)

    assert call_errors == [False]
    assert [e.type for e in events if e.type.startswith("approval")] == [
        "approval_requested",
        "approval_resolved",
    ]
    assert steps(events) == [
        ("subagent_start", "unknown", 0, 0),
        ("approval_ask", "ok", 1, 1),
        ("page_open", "ok", 1, 1),
    ]
    calls = [e.data for e in events if e.type == "tool_call"]
    assert [(c["name"], c.get("agent"), c.get("depth")) for c in calls] == [
        ("subagent", None, None),
        ("browser_navigate", 1, 1),
    ]
    usages = [e.data for e in events if e.type == "usage"]
    assert [usage.get("agent") for usage in usages] == [1, None]
    assert reply == MAIN_REPLY
    assert events[-1].type == "done"


def test_a_denied_approval_inside_a_sub_agent_ends_that_call_not_the_run(
    tmp_path: Path,
) -> None:
    events, reply, call_errors = run_replay(tmp_path, allow=False)

    assert call_errors == [True]
    assert steps(events) == [
        ("subagent_start", "unknown", 0, 0),
        ("approval_ask", "denied", 1, 1),
        ("page_open", "denied", 1, 1),
    ]
    assert reply == MAIN_REPLY
    assert events[-1].type == "done"


def test_a_recorded_foreign_sub_agent_type_cannot_reach_max_tools(tmp_path: Path) -> None:
    """Found in review 529 r2: the recorded stream's agent type is ``general-purpose``;
    Max refuses every call from a type it did not define, even before the CLI's
    deny-list could matter, so no card, gate or tool runs for it. The refusal records as
    a refused step with main's ``step_refused`` event (task 387), not a failed tool
    (found in the review of the round-3 merge)."""
    events, reply, call_errors = run_replay(tmp_path, allow=True, agent_type=None)

    assert call_errors == [True]
    assert steps(events) == [
        ("subagent_start", "unknown", 0, 0),
        ("page_open", "denied", 1, 1),
    ]
    refused = [e.data for e in events if e.type == "step_refused"]
    assert [(r["tool"], r["reason"]) for r in refused] == [("browser_navigate", "hard_denied")]
    assert [event.type for event in events if event.type.startswith("approval")] == []
    assert reply == MAIN_REPLY
    assert events[-1].type == "done"
