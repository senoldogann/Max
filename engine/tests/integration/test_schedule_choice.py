"""The model and effort a run asks for: the settings value or a schedule's own choice."""

import asyncio
from pathlib import Path

import pytest

from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from support.scheduler_fixture import (
    FakeClock,
    RecordingProvider,
    run_ids,
    seed_schedule,
    wait_done,
)


def _fire_one_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: ScheduleSpec
) -> list[ModelChoice]:
    """One scheduled run through the real scheduler; the choices it asked for."""

    async def scenario() -> list[ModelChoice]:
        settings = Settings(data_dir=tmp_path, claude_model="opus", claude_effort="low")
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        seed_schedule(settings, spec)
        async with app.router.lifespan_context(app):
            assert await clock.slept() == 10.0
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:00:01Z")
            assert await clock.slept() == 60.0
            [run_id] = run_ids(settings)
            await wait_done(settings, run_id)
        return provider.choices

    return asyncio.run(scenario())


_CRON = ScheduleSpec(prompt="Summarize", kind="cron", cron="0 9 * * *", approval_mode="full_auto")


def test_a_schedule_that_pins_a_model_and_effort_asks_for_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    choices = _fire_one_schedule(
        tmp_path, monkeypatch, _CRON.model_copy(update={"model": "haiku", "effort": "high"})
    )
    assert choices == [ModelChoice("haiku", "high")]


def test_a_schedule_without_its_own_choice_follows_the_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _fire_one_schedule(tmp_path, monkeypatch, _CRON) == [ModelChoice("opus", "low")]
