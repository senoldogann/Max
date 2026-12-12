"""Live tool cases: each case through the configured provider, first call scored (task 337).

Marked ``live``; skipped where the provider cannot serve Max's tools (no Claude CLI,
or ``MAX_PROVIDER=opencode-go``). Run with ``uv run pytest -m live tests/evals``.
"""

import asyncio
from pathlib import Path

import pytest

from support.evals.cases import CASES
from support.evals.runner import eval_provider, live_environment, run_case
from support.evals.tool_cases import ToolCase, first_call, score


def _marks(case: ToolCase) -> list[pytest.MarkDecorator]:
    marks = [pytest.mark.live]
    if case.xfail is not None:
        marks.append(pytest.mark.xfail(reason=case.xfail, strict=False))
    return marks


@pytest.mark.parametrize(
    "case", [pytest.param(case, id=case.id, marks=_marks(case)) for case in CASES]
)
def test_the_first_tool_call_passes_the_case(case: ToolCase, tmp_path: Path) -> None:
    provider = eval_provider(live_environment(), tmp_path)
    if isinstance(provider, str):
        pytest.skip(provider)
    calls = asyncio.run(run_case(provider, case, tmp_path))
    verdict = score(case, first_call(calls))
    assert verdict.passed, f"{case.id} ({case.failure}): {verdict.reason}"
