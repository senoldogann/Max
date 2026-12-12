"""Live tool cases: each case through the configured provider, first call scored (task 337).

Marked ``live`` and opt-in beyond the marker: without ``MAX_RUN_EVALS_LIVE=1``
every test here skips, so a plain ``uv run pytest`` on the owner's Mac never
spends his subscription. Run with
``MAX_RUN_EVALS_LIVE=1 uv run pytest -m live tests/evals``. Each case runs
REPEAT_RUNS times and must pass PASSING_RUNS of them.
"""

import asyncio
from pathlib import Path

import pytest

from maxd.providers.base import Provider
from support.evals.cases import CASES
from support.evals.runner import (
    LIVE_SKIP_REASON,
    PromptMode,
    eval_provider,
    live_environment,
    live_opted_in,
    run_case_repeated,
)
from support.evals.tool_cases import ToolCase


def _marks(case: ToolCase) -> list[pytest.MarkDecorator]:
    marks = [pytest.mark.live]
    if case.xfail is not None:
        marks.append(pytest.mark.xfail(reason=case.xfail, strict=False))
    return marks


def _provider(mode: PromptMode, scratch: Path) -> Provider:
    """The live provider for ``mode``, or skip: opt-in first, then availability."""
    environ = live_environment()
    if not live_opted_in(environ):
        pytest.skip(LIVE_SKIP_REASON)
    provider = eval_provider(environ, scratch, mode)
    if isinstance(provider, str):
        pytest.skip(provider)
    return provider


@pytest.mark.parametrize(
    "case", [pytest.param(case, id=case.id, marks=_marks(case)) for case in CASES]
)
def test_the_first_tool_call_passes_the_case(case: ToolCase, tmp_path: Path) -> None:
    provider = _provider("replace", tmp_path)
    report = asyncio.run(run_case_repeated(provider, case, tmp_path))
    assert report.passed, f"{case.id} ({case.failure}): {report.describe()}"


@pytest.mark.live
def test_replace_or_append_the_system_prompt(tmp_path: Path) -> None:
    """Which system-prompt mode serves Max better, per active case and mode.

    The product replaces Claude Code's prompt; Dot appended. This runs every
    active case in both modes and reports each outcome (run with ``-s`` to
    read it). Only the product mode must pass: the append numbers are the
    evidence for a later decision, not a gate, and nothing here changes
    which mode the product uses."""
    active = [case for case in CASES if case.xfail is None]
    lines: list[str] = []
    replace_failed: list[str] = []
    for mode in ("replace", "append"):
        mode_scratch = tmp_path / mode
        mode_scratch.mkdir()
        provider = _provider(mode, mode_scratch)
        for case in active:
            case_scratch = mode_scratch / case.id
            case_scratch.mkdir()
            report = asyncio.run(run_case_repeated(provider, case, case_scratch))
            lines.append(f"{mode}: {report.describe()}")
            if mode == "replace" and not report.passed:
                replace_failed.append(report.describe())
    print("\n".join(lines))
    assert replace_failed == [], "\n".join([*lines, "replace mode failed a case"])
