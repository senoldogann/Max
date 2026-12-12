"""Live tone tests: the task 256 scenarios against the real Claude Code CLI.

Marked ``live``; skipped where ``claude`` is not installed (CI). The lead runs
them on the Mac with ``uv run pytest -m live``. Each scenario sends the full
system prompt (base prompt, empty soul and memory, the context block with the
daily-rhythm line) and the owner's turn with its ``[Current time]`` line, then
grades the reply with the same checker the scripted tests pin.
"""

import asyncio
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.agent.prompt import (
    base_system_prompt,
    build_system_prompt,
    context_block,
    with_current_time,
)
from maxd.memory import MemoryContents
from maxd.providers.base import ChatMessage, TextDelta
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from support.tone import SCENARIOS, ToneScenario, sentence_count, tone_problems

_CLAUDE = shutil.which("claude")


def _reply(tmp_path: Path, scenario: ToneScenario) -> str:
    assert _CLAUDE is not None
    provider = ClaudeSubscriptionProvider(executable=Path(_CLAUDE), cwd=tmp_path)
    contents = MemoryContents("", "", "00000000000000aa", "00000000000000bb")
    context = context_block(datetime.now(UTC), "Europe/Istanbul", "tr-TR")
    prompt = build_system_prompt(base_system_prompt("claude-subscription"), contents, context)
    history = with_current_time(
        [ChatMessage("user", scenario.prompt)], f"[Current time: {scenario.current_time}]"
    )

    async def collect() -> str:
        events = [event async for event in provider.stream(history, prompt, None)]
        return "".join(event.text for event in events if isinstance(event, TextDelta))

    return asyncio.run(collect())


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
@pytest.mark.parametrize("scenario", SCENARIOS, ids=[scenario.name for scenario in SCENARIOS])
def test_the_live_reply_keeps_the_tone(tmp_path: Path, scenario: ToneScenario) -> None:
    reply = _reply(tmp_path, scenario)
    assert tone_problems(reply) == [], reply
    if scenario.must_contain is not None:
        assert scenario.must_contain in reply, reply
    if scenario.max_sentences is not None:
        assert sentence_count(reply) <= scenario.max_sentences, reply
