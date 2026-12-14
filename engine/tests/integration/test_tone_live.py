"""Live tone tests: the task 256 scenarios against the real Claude Code CLI.

Marked ``live``; skipped where ``claude`` is not installed (CI). The lead runs
them on the Mac with ``uv run pytest -m live``. Each scenario sends the full
system prompt (base prompt, empty soul and memory, the context block with the
daily-rhythm line) and the owner's turn with its ``[Current time]`` line, then
grades the reply with the same checker the scripted tests pin. A failure shows
the reply and how the stream put it together; a retried message is not visible
in it.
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
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, ProviderEvent
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from support.tone import (
    SCENARIOS,
    ToneScenario,
    reply_text,
    sentence_count,
    stream_shape,
    tone_problems,
)

_CLAUDE = shutil.which("claude")


def _events(tmp_path: Path, scenario: ToneScenario) -> list[ProviderEvent]:
    assert _CLAUDE is not None
    provider = ClaudeSubscriptionProvider(executable=Path(_CLAUDE), cwd=tmp_path)
    contents = MemoryContents(
        "", "", "", "00000000000000aa", "00000000000000bb", "00000000000000cc"
    )
    context = context_block(datetime.now(UTC), "Europe/Istanbul", "tr-TR")
    prompt = build_system_prompt(base_system_prompt("claude-subscription"), contents, context)
    history = with_current_time(
        [ChatMessage("user", scenario.prompt)], f"[Current time: {scenario.current_time}]"
    )

    async def collect() -> list[ProviderEvent]:
        return [event async for event in provider.stream(history, prompt, None, CLI_DEFAULT)]

    return asyncio.run(collect())


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
@pytest.mark.parametrize("scenario", SCENARIOS, ids=[scenario.name for scenario in SCENARIOS])
def test_the_live_reply_keeps_the_tone(tmp_path: Path, scenario: ToneScenario) -> None:
    events = _events(tmp_path, scenario)
    reply = reply_text(events)
    shown = f"{reply}\n\nHow the stream put it together:\n{stream_shape(events)}"
    assert tone_problems(reply) == [], shown
    if scenario.must_contain is not None:
        assert scenario.must_contain in reply, shown
    if scenario.max_sentences is not None:
        assert sentence_count(reply) <= scenario.max_sentences, shown
