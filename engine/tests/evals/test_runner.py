"""The live runner without a live provider: scripted events, repeats, opt-in (task 337)."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest

from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, ToolCall
from support.evals.cases import CASES
from support.evals.runner import (
    PASSING_RUNS,
    REPEAT_RUNS,
    ProviderRunError,
    append_command,
    live_opted_in,
    run_case,
    run_case_repeated,
)

_CASE = next(case for case in CASES if case.id == "schedule-in-the-owners-zone")
_GOOD = ToolCall("t1", "schedule_create", '{"kind": "cron", "cron": "0 8 * * *"}')
_BAD = ToolCall("t2", "desktop_act", "{}")


class _ScriptedProvider:
    """One scripted event list per run, in order; the prompt is not read."""

    def __init__(self, runs: Sequence[Sequence[StreamEvent]]) -> None:
        self._runs = list(runs)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, mcp
        for event in self._runs.pop(0):
            yield event


def test_a_provider_error_fails_with_its_code_and_message(tmp_path: Path) -> None:
    provider = _ScriptedProvider([[Error("quota", "the usage window is used up")]])
    with pytest.raises(ProviderRunError) as raised:
        asyncio.run(run_case(provider, _CASE, tmp_path))
    assert raised.value.code == "quota"
    assert "quota" in str(raised.value)
    assert "the usage window is used up" in str(raised.value)


def test_the_first_tool_call_is_kept(tmp_path: Path) -> None:
    provider = _ScriptedProvider([[_GOOD, Done()]])
    assert asyncio.run(run_case(provider, _CASE, tmp_path)) == (_GOOD,)


def test_a_case_passes_when_enough_repeats_pass(tmp_path: Path) -> None:
    provider = _ScriptedProvider([[_GOOD], [_BAD], [_GOOD]])
    report = asyncio.run(run_case_repeated(provider, _CASE, tmp_path))
    assert len(report.outcomes) == REPEAT_RUNS
    assert [outcome.passed for outcome in report.outcomes] == [True, False, True]
    assert report.passed
    assert f"{PASSING_RUNS} of {REPEAT_RUNS}" in report.describe()


def test_a_case_fails_when_too_few_repeats_pass(tmp_path: Path) -> None:
    provider = _ScriptedProvider([[_BAD], [_GOOD], [_BAD]])
    report = asyncio.run(run_case_repeated(provider, _CASE, tmp_path))
    assert not report.passed


def test_live_evals_need_the_opt_in() -> None:
    assert not live_opted_in({})
    assert not live_opted_in({"MAX_RUN_EVALS_LIVE": "0"})
    assert live_opted_in({"MAX_RUN_EVALS_LIVE": "1"})


def test_the_append_command_only_swaps_the_prompt_flag(tmp_path: Path) -> None:
    command = append_command(Path("claude"), tmp_path / "prompt.md", None, ())
    assert "--append-system-prompt-file" in command
    assert "--system-prompt-file" not in command
