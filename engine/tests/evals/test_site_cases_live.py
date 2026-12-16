"""Live site evals: the real agent fills the local task site (task 355).

Marked ``live`` and opt-in beyond the marker, like the tool cases: without
``MAX_RUN_EVALS_LIVE=1`` every test here skips. Run with
``MAX_RUN_EVALS_LIVE=1 uv run pytest -m live tests/evals``. Each task runs
REPEAT_RUNS times and must pass PASSING_RUNS of them.
"""

import asyncio
from pathlib import Path

import pytest

from maxd.providers.base import Provider
from support.evals.runner import (
    LIVE_SKIP_REASON,
    eval_provider,
    live_environment,
    live_opted_in,
)
from support.evals.site import SiteTask
from support.evals.site_runner import run_site_repeated
from support.evals.site_tasks import SITE_TASKS


def _provider(scratch: Path) -> Provider:
    """The live provider, or skip: opt-in first, then availability."""
    environ = live_environment()
    if not live_opted_in(environ):
        pytest.skip(LIVE_SKIP_REASON)
    provider = eval_provider(environ, scratch, "replace")
    if isinstance(provider, str):
        pytest.skip(provider)
    return provider


@pytest.mark.live
@pytest.mark.parametrize("task", SITE_TASKS, ids=[task.id for task in SITE_TASKS])
def test_the_real_agent_posts_the_task_site_form(task: SiteTask, tmp_path: Path) -> None:
    """Scores what the site recorded: a reply claiming success with no post fails."""
    provider = _provider(tmp_path)
    report = asyncio.run(run_site_repeated(provider, task, tmp_path))
    assert report.passed, f"{task.id}: {report.describe()}"
