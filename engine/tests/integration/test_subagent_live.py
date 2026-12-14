"""Live test: the owner's Claude Code CLI starts a sub-agent that calls Max (task 547).

Marked ``live``; skipped where ``claude`` is not installed (CI). The lead runs it on the
Mac with ``uv run pytest -m live tests/integration/test_subagent_live.py``. It spends one
short run of the owner's subscription: the main agent hands one lookup to one sub-agent,
the sub-agent calls ``goal_list`` through Max's MCP server, and the main agent answers.
"""

import asyncio
import shutil
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import uvicorn

from maxd.agent.prompt import base_system_prompt
from maxd.agent.run_context import RunContext
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import create_app_with_mcp
from maxd.api.run_execute import (
    RunPlan,
    RunToolAccess,
    execute_run,
    finish_existing_run,
    keep_event,
)
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.json_types import JsonValue
from maxd.providers.base import ChatMessage, ProviderPrompt
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.runs import Run
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_CLAUDE = shutil.which("claude")
_LIVE_TIMEOUT_SECONDS = 300
_PROMPT = (
    "Start exactly one max-worker sub-agent with the Agent tool. Tell it to call the "
    "goal_list tool and report the goal it returns. Then tell me that goal in one short sentence."
)


def _index(value: JsonValue) -> int:
    """A stored agent index or depth; an absent one is the main agent's 0."""
    return value if isinstance(value, int) else 0


@asynccontextmanager
async def _serve(
    listener: socket.socket, settings: Settings, mcp: LocalMcp
) -> AsyncGenerator[None]:
    provider = ClaudeSubscriptionProvider(Path(_CLAUDE or "claude"), settings.data_dir)
    app = create_app_with_mcp(settings, provider, mcp)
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


def _goal_mcp(tmp_path: Path, fixture: PolicyFixture, reached: list[str]) -> LocalMcp:
    """Max's MCP server with one ``goal_list`` that records the run each call came from."""

    async def goal_list(run: RunContext, _arguments: JsonObject) -> ToolResult:
        reached.append(run.run_id)
        return ToolResult("One goal: learn Turkish by June.", False)

    registry = ToolRegistry(
        ((ToolSpec("goal_list", "List goals.", {"type": "object"}), goal_list),)
    )
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    return LocalMcp(browser, registry, fixture.tokens)


def _plan(fixture: PolicyFixture, port: int) -> RunPlan:
    return RunPlan(
        prompt=lambda: ProviderPrompt(
            [ChatMessage("user", _PROMPT)], base_system_prompt("claude-subscription")
        ),
        access=RunToolAccess(
            f"http://127.0.0.1:{port}{MCP_PATH}", fixture.tokens, True, fixture.policy
        ),
        keep=keep_event,
        choice=fixture.settings.claude_choice,
    )


async def _run_live(tmp_path: Path, fixture: PolicyFixture, mcp: LocalMcp, record: Run) -> None:
    """Serve Max's MCP tools and run the queued chat run on the owner's CLI."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = int(listener.getsockname()[1])
        # The server only serves MCP; its own data dir keeps its start-up
        # recovery away from the run this test queued.
        served = Settings(data_dir=tmp_path / "server", port=port)
        async with _serve(listener, served, mcp), asyncio.timeout(_LIVE_TIMEOUT_SECONDS):
            await execute_run(
                fixture.settings,
                ClaudeSubscriptionProvider(Path(_CLAUDE or "claude"), tmp_path),
                fixture.broker,
                record,
                _plan(fixture, port),
                None,
                None,
                True,
                finish_existing_run,
            )


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_a_live_sub_agent_calls_max_and_its_step_is_stored_under_its_agent(
    tmp_path: Path,
) -> None:
    assert _CLAUDE is not None
    fixture = PolicyFixture(tmp_path, 30)
    reached: list[str] = []
    mcp = _goal_mcp(tmp_path, fixture, reached)
    database = fixture.settings.database_path
    chat = ConversationStore(database).create_conversation("live")
    record = enqueue(
        database, MessageRun(chat.id, _PROMPT, "claude-subscription", "full_auto", None)
    )
    assert record is not None

    asyncio.run(_run_live(tmp_path, fixture, mcp, record))

    events = RunStore(database).list_events(record.id, 0)
    assert events[-1].type == "done", events[-1].data
    calls = [event.data for event in events if event.type == "tool_call"]
    assert any(call["name"] == "subagent" and "agent" not in call for call in calls)
    assert any(call["name"] == "goal_list" and _index(call.get("agent")) >= 1 for call in calls)
    assert reached == [record.id]
    steps = [event.data for event in events if event.type == "tool_step"]
    [goal_step] = [step for step in steps if step["kind"] == "goal_read"]
    assert _index(goal_step["agent"]) >= 1 and _index(goal_step["depth"]) >= 1
    assert any(event.type == "usage" and "agent" in event.data for event in events)
    messages = ConversationStore(database).list_messages(chat.id)
    [reply] = [message.text for message in messages if message.role == "assistant"]
    assert "turkish" in reply.lower()
