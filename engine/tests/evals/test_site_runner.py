"""The site runner without a live provider: repeats, stop on provider error (task 355)."""

import asyncio
from pathlib import Path

import pytest

from support.evals.runner import PASSING_RUNS, REPEAT_RUNS, ProviderRunError
from support.evals.site import SiteTask
from support.evals.site_runner import repeat_task
from support.evals.site_tasks import CONTACT_FORM
from support.evals.tool_cases import Verdict

_PASS = Verdict(True, "the site took 1 post at /contact as expected")
_FAIL = Verdict(False, "the site took 0 posts at /contact, not 1")


def test_a_site_task_runs_repeat_times_and_passes_on_enough_passes(tmp_path: Path) -> None:
    calls: list[Path] = []
    verdicts = [_PASS, _FAIL, _PASS]

    async def run(task: SiteTask, scratch: Path) -> Verdict:
        assert task is CONTACT_FORM
        calls.append(scratch)
        return verdicts.pop(0)

    report = asyncio.run(repeat_task(run, CONTACT_FORM, tmp_path))
    assert len(calls) == REPEAT_RUNS
    assert [path.name for path in calls] == [f"run-{i + 1}" for i in range(REPEAT_RUNS)]
    assert all(path.is_dir() for path in calls)
    assert report.passed
    assert f"{PASSING_RUNS} of {REPEAT_RUNS}" in report.describe()


def test_a_site_task_fails_when_too_few_repeats_pass(tmp_path: Path) -> None:
    verdicts = [_FAIL, _PASS, _FAIL]

    async def run(task: SiteTask, scratch: Path) -> Verdict:
        del task, scratch
        return verdicts.pop(0)

    report = asyncio.run(repeat_task(run, CONTACT_FORM, tmp_path))
    assert not report.passed
    assert "took 0 posts" in report.describe()


def test_a_provider_error_fails_the_site_case_at_once(tmp_path: Path) -> None:
    calls = 0

    async def run(task: SiteTask, scratch: Path) -> Verdict:
        nonlocal calls
        del task, scratch
        calls += 1
        raise ProviderRunError("quota", "the usage window is used up")

    with pytest.raises(ProviderRunError) as raised:
        asyncio.run(repeat_task(run, CONTACT_FORM, tmp_path))
    assert calls == 1
    assert raised.value.code == "quota"
