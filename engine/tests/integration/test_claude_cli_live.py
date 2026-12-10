"""Live test: one short run through the owner's real Claude Code CLI.

Marked ``live``; skipped where ``claude`` is not installed (CI). The lead runs it on the Mac.
"""

import asyncio
import shutil
from pathlib import Path

import pytest

from maxd.agent.prompt import BASE_SYSTEM_PROMPT
from maxd.providers.base import ChatMessage, Done, StreamEvent, TextDelta, Usage
from maxd.providers.claude_cli import ClaudeSubscriptionProvider

_CLAUDE = shutil.which("claude")


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_a_short_run_streams_text_usage_and_done(tmp_path: Path) -> None:
    assert _CLAUDE is not None
    provider = ClaudeSubscriptionProvider(
        executable=Path(_CLAUDE),
        system_prompt=BASE_SYSTEM_PROMPT,
        cwd=tmp_path,
        mcp_connection=None,
    )
    history = [
        ChatMessage(role="user", text="My favourite colour is teal. Just say ok."),
        ChatMessage(role="assistant", text="ok"),
        ChatMessage(role="user", text="What is my favourite colour? Answer with one word."),
    ]

    async def collect() -> list[StreamEvent]:
        return [event async for event in provider.stream(history)]

    events = asyncio.run(collect())
    text = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert "teal" in text.lower()
    assert isinstance(events[-2], Usage)
    assert isinstance(events[-1], Done)
