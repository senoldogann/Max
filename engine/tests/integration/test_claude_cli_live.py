"""Live tests: short runs through the owner's real Claude Code CLI.

Marked ``live``; skipped where ``claude`` is not installed (CI). The lead runs them on the Mac.
"""

import asyncio
import json
import shutil
from pathlib import Path

import pytest

from maxd.agent.prompt import base_system_prompt
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderEvent,
    TextDelta,
    ToolCall,
    Usage,
)
from maxd.providers.claude_cli import ClaudeSubscriptionProvider

_CLAUDE = shutil.which("claude")


def _run(
    tmp_path: Path, history: list[ChatMessage], mcp: McpConnection | None
) -> list[ProviderEvent]:
    assert _CLAUDE is not None
    provider = ClaudeSubscriptionProvider(executable=Path(_CLAUDE), cwd=tmp_path)
    prompt = base_system_prompt("claude-subscription")

    async def collect() -> list[ProviderEvent]:
        return [event async for event in provider.stream(history, prompt, mcp)]

    return asyncio.run(collect())


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_a_short_run_streams_text_usage_and_done(tmp_path: Path) -> None:
    history = [
        ChatMessage(role="user", text="My favourite colour is teal. Just say ok."),
        ChatMessage(role="assistant", text="ok"),
        ChatMessage(role="user", text="What is my favourite colour? Answer with one word."),
    ]
    events = _run(tmp_path, history, None)
    text = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert "teal" in text.lower()
    assert isinstance(events[-2], Usage)
    assert isinstance(events[-1], Done)


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_a_chat_run_searches_the_web_with_the_cli_search_tool(tmp_path: Path) -> None:
    # No Max tools are served here: the run only needs the CLI's own search.
    access = McpConnection("http://127.0.0.1:1/mcp", "live-fixture-token", web_search=True)
    question = "Who won the most recent Formula 1 drivers' championship? Search the web."
    events = _run(tmp_path, [ChatMessage(role="user", text=question)], access)
    searches = [event for event in events if isinstance(event, ToolCall)]
    assert searches
    assert {search.name for search in searches} == {"web_search"}
    arguments = json.loads(searches[0].arguments_json or "{}")
    assert isinstance(arguments.get("query"), str)
    assert "".join(event.text for event in events if isinstance(event, TextDelta)).strip()
    assert isinstance(events[-1], Done)
