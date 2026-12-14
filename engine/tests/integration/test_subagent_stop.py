"""Stopping a run while a sub-agent works kills it, and nothing it calls later gets in.

Task 547. A stand-in for ``claude`` prints the recorded 2.1.347 stream up to the
sub-agent's MCP call, records its pid and the run token it was handed, then waits as a
sub-agent waiting on a slow tool would. The owner's stop cancels the run task (what
``RunStopper`` does); the CLI process, sub-agents included since they run inside it, must
be gone, and a call made afterwards with the run's token must never reach the registry.
"""

import asyncio
import os
from pathlib import Path

import httpx
import pytest

from maxd.agent.run_context import RunContext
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
from maxd.providers.base import ChatMessage, ProviderPrompt
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.providers.claude_cli.parse import MCP_TOKEN_ENV
from maxd.store import ConversationStore, RunStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.runs import Run
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_FIXTURE = Path(__file__).parents[1] / "unit" / "providers" / "fixtures" / "claude_subagent.jsonl"

_FAKE_CLAUDE = """#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("2.1.347 (Claude Code)")
    sys.exit(0)
here = Path(sys.argv[0]).parent
sys.stdin.read()
for raw in Path({fixture!r}).read_text(encoding="utf-8").splitlines():
    print(raw, flush=True)
    line = json.loads(raw)
    if line.get("type") == "assistant" and line.get("parent_tool_use_id"):
        break
(here / "token").write_text(os.environ[{token_env!r}])
(here / "pid").write_text(str(os.getpid()))
time.sleep(60)
"""


def _fake_claude(tmp_path: Path) -> Path:
    script = tmp_path / "claude"
    script.write_text(
        _FAKE_CLAUDE.format(fixture=str(_FIXTURE), token_env=MCP_TOKEN_ENV), encoding="utf-8"
    )
    script.chmod(0o755)
    return script


def _navigate_mcp(tmp_path: Path, fixture: PolicyFixture, reached: list[str]) -> LocalMcp:
    """Max's MCP server with one ``browser_navigate`` that records every URL it opens."""

    async def navigate(_run: RunContext, arguments: JsonObject) -> ToolResult:
        reached.append(str(arguments.get("url")))
        return ToolResult("opened", False)

    spec = ToolSpec("browser_navigate", "Open a page.", {"type": "object"})
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    return LocalMcp(browser, ToolRegistry(((spec, navigate),)), fixture.tokens)


def _plan(fixture: PolicyFixture) -> RunPlan:
    return RunPlan(
        prompt=lambda: ProviderPrompt([ChatMessage("user", "go")], "system"),
        access=RunToolAccess("http://127.0.0.1:9/mcp", fixture.tokens, True, fixture.policy),
        keep=keep_event,
        choice=fixture.settings.claude_choice,
    )


async def _late_call(mcp: LocalMcp, token: str) -> int:
    """A sub-agent's MCP call after the stop, with the run's token; its HTTP status."""
    transport = httpx.ASGITransport(app=mcp)
    async with (
        mcp.sessions.run(),
        httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client,
    ):
        late = await client.post(
            MCP_PATH,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "browser_navigate",
                    "arguments": {"url": "https://example.com/"},
                    "_meta": {PROVIDER_CALL_ID_META: "toolu_fixture01"},
                },
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
            },
        )
    return late.status_code


async def _stop_once_the_sub_agent_called(
    tmp_path: Path, fixture: PolicyFixture, record: Run
) -> None:
    """Start the run on the stand-in CLI, and stop it once the sub-agent's call is stored."""
    store = RunStore(fixture.settings.database_path)

    def sub_agent_called() -> bool:
        return any(
            event.type == "tool_call" and event.data.get("agent") == 1
            for event in store.list_events(record.id, 0)
        )

    provider = ClaudeSubscriptionProvider(_fake_claude(tmp_path), tmp_path)
    run = asyncio.create_task(
        execute_run(
            fixture.settings,
            provider,
            fixture.broker,
            record,
            _plan(fixture),
            None,
            None,
            True,
            finish_existing_run,
        )
    )
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (sub_agent_called() and (tmp_path / "pid").exists()):
            await asyncio.sleep(0.02)
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run


def test_stop_during_a_sub_agent_kills_it_and_no_later_call_reaches_the_registry(
    tmp_path: Path,
) -> None:
    fixture = PolicyFixture(tmp_path, 30)
    database = fixture.settings.database_path
    chat = ConversationStore(database).create_conversation("stop")
    record = enqueue(database, MessageRun(chat.id, "go", "claude-subscription", "full_auto", None))
    assert record is not None
    reached: list[str] = []
    mcp = _navigate_mcp(tmp_path, fixture, reached)

    async def scenario() -> int:
        await _stop_once_the_sub_agent_called(tmp_path, fixture, record)
        return await _late_call(mcp, (tmp_path / "token").read_text(encoding="utf-8"))

    status = asyncio.run(scenario())

    pid = int((tmp_path / "pid").read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert status == 401
    assert reached == []
