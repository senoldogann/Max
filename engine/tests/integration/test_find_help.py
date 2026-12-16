"""Task 619: help only reads descriptions from the caller's own MCP catalog."""

import asyncio
from pathlib import Path

import httpx
import pytest

from maxd.agent.prompt_claude import SUB_AGENT_TYPE
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tool_effect import tool_effect
from maxd.agent.tools.find_help import with_find_help
from maxd.agent.tools.mcp_server import MCP_PATH, PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.evals.surface import served_tools


async def _never_call(run: RunContext, args: JsonObject) -> ToolResult:
    pytest.fail("A help lookup must not invoke a matching tool.")


def _entry(name: str, description: str) -> ToolSpec:
    return ToolSpec(name, description, {"type": "object"}, lambda _: True)


def test_help_is_registered_and_read_only() -> None:
    assert [spec.name for spec in served_tools()].count("find_help") == 1
    assert tool_effect("find_help") == "read_only"


def test_help_ranks_exact_names_limits_results_and_omits_unknowns() -> None:
    names = [f"calendar_extra_{i}" for i in range(10)]
    specs = [_entry(name, "Read calendar events. " * 50) for name in names]
    specs.append(_entry("calendar_events", "List upcoming calendar events."))
    specs.append(_entry("text_search", "Find text passages."))
    registry = with_find_help(ToolRegistry([(spec, _never_call) for spec in specs]))
    run = RunContext("fixture", "full_auto", None, "chat", ConversationTaint(False))
    result = asyncio.run(registry.call(run, "find_help", {"need": "calendar_events"}))
    assert not result.is_error
    lines = result.text.splitlines()
    assert lines[1].startswith("- calendar_events:")
    assert len(lines) == 7  # heading and at most six matches
    assert all(len(line) < 280 for line in lines)
    assert "text_search" not in result.text
    for need in ("nonexistent-capability", " 	 ", "  " * 160):
        result = asyncio.run(registry.call(run, "find_help", {"need": need}))
        assert need not in result.text
        assert "calendar_events" not in result.text


@pytest.mark.parametrize(
    "arguments", [{}, {"need": 12}, {"need": "x" * 301}, {"need": "calendar", "execute": True}]
)
def test_bad_arguments_are_refused(arguments: JsonObject) -> None:
    registry = with_find_help(ToolRegistry(()))
    result = asyncio.run(
        registry.call(
            RunContext("fixture", "full_auto", None, "chat", ConversationTaint(False)),
            "find_help",
            arguments,
        )
    )
    assert result.is_error


async def _help_over_mcp(tmp_path: Path) -> None:
    offered = [
        _entry("calendar_events", "List calendar events."),
        _entry("schedule_create", "Schedule an event after approval."),
    ]
    not_offered = _entry("connector_calendar_hidden", "Calendar events from elsewhere.")
    registry = ToolRegistry([(spec, _never_call) for spec in [*offered, not_offered]])
    registry = with_find_help(registry.restricted(frozenset(s.name for s in offered)))
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    tokens = RunTokens()
    run = RunContext("fixture", "full_auto", None, "chat", ConversationTaint(False))
    run.activity.sub_agents = True
    run.activity.note_call_agent("main", 0, 0)
    run.activity.note_call_agent("worker", 1, 1, SUB_AGENT_TYPE)
    mcp = LocalMcp(browser, registry, tokens)
    headers = {
        "Authorization": f"Bearer {tokens.mint(run)}",
        "Accept": "application/json, text/event-stream",
    }
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
    async with (
        mcp.sessions.run(),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mcp), base_url="http://127.0.0.1"
        ) as client,
    ):
        for caller in ("main", "worker"):
            response = await client.post(
                MCP_PATH,
                headers=headers,
                json={
                    **call,
                    "params": {
                        "name": "find_help",
                        "arguments": {"need": "calendar schedule event"},
                        "_meta": {PROVIDER_CALL_ID_META: caller},
                    },
                },
            )
            assert response.status_code == 200
            assert not response.json()["result"].get("isError")
            assert "calendar_events" in response.text
            assert "connector_calendar_hidden" not in response.text
            assert ("schedule_create" in response.text) == (caller == "main")


def test_help_over_mcp_respects_the_registry_and_worker_limits(tmp_path: Path) -> None:
    asyncio.run(_help_over_mcp(tmp_path))
