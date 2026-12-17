"""Offline diagnostics through a fake, local Claude executable."""

import asyncio
import json
import shlex
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.json_logging import JsonFormatter
from maxd.json_types import JsonObject
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, Error, ProviderEvent, TextDelta, ToolCall, Usage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider, McpConnection
from maxd.providers.user_input import skill_user_input
from support.gates import FullAutoGate

_TOKEN = "private-fixture-mcp-token"
_PRIVATE_INPUT = "private-fixture-value"


def _fake_run(tmp_path: Path, script: str) -> list[ProviderEvent]:
    connection = McpConnection("http://127.0.0.1:8770/mcp", _TOKEN)
    return _fake_run_with(tmp_path, script, connection)


def _fake_run_with(
    tmp_path: Path, script: str, connection: McpConnection | None, *, prompt: str = "hello"
) -> list[ProviderEvent]:
    executable = tmp_path / "fake-claude"
    executable.write_text("#!/bin/sh\ncat >/dev/null\n" + script, encoding="utf-8")
    executable.chmod(0o700)
    provider = ClaudeSubscriptionProvider(executable, tmp_path)

    async def collect() -> list[ProviderEvent]:
        return [
            event
            async for event in provider.stream(
                [ChatMessage("user", prompt)], "", connection, CLI_DEFAULT
            )
        ]

    return asyncio.run(collect())


def test_provider_preserves_text_turns_but_ignores_thinking_and_nested_text(tmp_path: Path) -> None:
    recording = Path(__file__).parent / "fixtures" / "claude_reply_turns.jsonl"
    assert _fake_run(tmp_path, f"cat {shlex.quote(str(recording))}\n") == [
        TextDelta("I will "),
        TextDelta("check the notes."),
        ToolCall("fixture-tool-browser_navigate", "browser_navigate", "{}"),
        ToolCall("fixture-tool-browser_snapshot", "browser_snapshot", "{}"),
        TextDelta("\n\nThe weekly notes ", starts_turn=True),
        TextDelta("are ready."),
        Usage(8, 5, fresh_input_tokens=8),
        Done(),
    ]


def test_early_exit_keeps_redacted_stderr(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    events = _fake_run(
        tmp_path, 'printf "cannot start: Bearer %s" "$MAX_LOCAL_MCP_TOKEN" >&2\nexit 3\n'
    )
    assert events == [
        Error(
            "transient",
            "claude exited with code 3 before finishing: cannot start: Bearer [redacted]",
        )
    ]
    record = next(record for record in caplog.records if record.msg == "claude_run_ended_early")
    rendered = JsonFormatter().format(record)
    assert '"stderr_tail": "cannot start: Bearer [redacted]"' in rendered
    assert _TOKEN not in rendered


def test_bad_stream_excerpt_is_redacted_before_logging(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    events = _fake_run(tmp_path, 'printf \'"%s"\\n\' "$MAX_LOCAL_MCP_TOKEN"\n')
    assert events == [Error("malformed", 'Claude sent invalid stream data: "[redacted]"')]
    record = next(record for record in caplog.records if record.msg == "claude_stream_malformed")
    rendered = JsonFormatter().format(record)
    assert '"line_excerpt"' in rendered
    assert _TOKEN not in rendered


class _BrokenBrowser(BrowserService):
    async def session(self) -> ChromeSession:
        raise PlaywrightError(f"Browser operation timed out; filled {_PRIVATE_INPUT}")


def test_browser_failure_logs_action_and_trace_without_typed_values(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    browser = _BrokenBrowser(BrowserConfig(tmp_path, tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS)
    result = asyncio.run(
        BrowserTools(browser, FullAutoGate())
        .registry()
        .call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "browser_navigate",
            {"url": "https://example.test/"},
        )
    )
    assert result.is_error
    record = next(record for record in caplog.records if record.msg == "browser_tool_failed")
    rendered = JsonFormatter().format(record)
    assert '"tool": "browser_navigate"' in rendered
    assert '"error": "browser operation timed out"' in rendered
    assert '"exception": "Traceback' in rendered
    assert "private-fixture-value" not in rendered


def test_mcp_wait_is_set_in_the_child_environment(tmp_path: Path) -> None:
    script = (
        'printf "tool timeout: %s tool search: %s" '
        '"$MCP_TOOL_TIMEOUT" "$ENABLE_TOOL_SEARCH" >&2\nexit 3\n'
    )
    [event] = _fake_run(tmp_path, script)
    assert isinstance(event, Error)
    # Tool search is pinned on for Max's runs (task 343), whatever the shell set.
    assert "tool timeout: 720000 tool search: true" in event.message


_PRINT_TOOLS = """\
while [ $# -gt 0 ]; do
  if [ "$1" = "--tools" ]; then printf "tools=[%s]" "$2" >&2; fi
  shift
done
exit 3
"""


@pytest.mark.parametrize(
    ("connection", "tools"),
    [
        # Search is Max's own web_search over MCP (task 351): no run is handed the
        # CLI's WebSearch. A chat or scheduled run may also start sub-agents (task 547).
        (
            McpConnection("http://127.0.0.1:8770/mcp", _TOKEN, sub_agents=True),
            "ToolSearch,Agent",
        ),
        # A run with Max's tools and no sub-agents gets ToolSearch alone, so its
        # rarely used definitions stay deferred (task 343).
        (McpConnection("http://127.0.0.1:8770/memory-mcp", _TOKEN), "ToolSearch"),
        (None, ""),
    ],
    ids=["chat", "memory-tidy", "text-job"],
)
def test_no_run_is_offered_the_clis_own_web_search(
    tmp_path: Path, connection: McpConnection | None, tools: str
) -> None:
    [event] = _fake_run_with(tmp_path, _PRINT_TOOLS, connection)
    assert isinstance(event, Error)
    assert f"tools=[{tools}]" in event.message


def test_skill_proposal_arguments_are_never_emitted_in_tool_events(tmp_path: Path) -> None:
    """Task 236: proposal input belongs to MCP review, not the public run event."""
    tool: JsonObject = {
        "type": "tool_use",
        "id": "skill",
        "name": "mcp__max__skill_propose",
        "input": {"instructions": "fixture private proposal instructions"},
    }
    frames: list[JsonObject] = [
        {
            "type": "stream_event",
            "event": {"type": "content_block_start", "content_block": {**tool, "input": {}}},
        },
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "delta": {
                    "type": "input_json_delta",
                    "partial_json": '{"instructions":"fixture private proposal instructions"}',
                },
            },
        },
        {
            "type": "assistant",
            "message": {
                "content": [
                    tool,
                    {
                        "type": "tool_use",
                        "id": "other",
                        "name": "mcp__max__browser_navigate",
                        "input": {"url": "https://example.test/"},
                    },
                ]
            },
        },
        {"type": "result", "is_error": False, "usage": {}},
    ]
    script = "cat <<'EOF'\n" + "\n".join(map(json.dumps, frames)) + "\nEOF\n"
    assert _fake_run(tmp_path, script) == [
        ToolCall("skill", "skill_propose"),
        ToolCall("other", "browser_navigate", '{"url": "https://example.test/"}'),
        Usage(0, 0),
        Done(),
    ]


@pytest.mark.parametrize(
    "script",
    (
        "cat <<'EOF'\nfixture private instructions\nEOF\n",
        "printf 'fixture private instructions' >&2\nexit 3\n",
    ),
)
def test_skill_input_error_never_echoes_a_private_diagnostic(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, script: str
) -> None:
    prompt = skill_user_input("fixture private instructions", "")
    [event] = _fake_run_with(tmp_path, script, None, prompt=prompt)
    assert isinstance(event, Error)
    assert "fixture private instructions" not in event.message
    assert all(
        "fixture private instructions" not in JsonFormatter().format(record)
        for record in caplog.records
    )
