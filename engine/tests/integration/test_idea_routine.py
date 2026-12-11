"""The built-in morning summary starter (task 285): offered once, never duplicated."""

from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest

from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RUN_LIMITS, RunLauncher
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.ideas.routine import MORNING_SUMMARY_CRON, has_morning_summary, morning_summary_idea
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import GoalStore, ScheduleStore

#: 00:05 in Istanbul: the starter does not wait for the 09:00 ideas run.
_NOW = datetime(2026, 12, 10, 21, 5, tzinfo=UTC)
_ZONE = "Europe/Istanbul"


def _ready() -> None:
    raise AssertionError("the starter must not check desktop access")


def _generation(settings: Settings, locale: str) -> IdeaGeneration:
    """No provider, no goals, template memory: a brand-new install."""
    files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    RunStore(settings.database_path).initialize()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
    return IdeaGeneration(
        IdeaStore(settings.data_dir / "ideas.json"),
        files,
        GoalStore(settings.database_path),
        RunLauncher(settings, None, _ready, None, broker, RUN_LIMITS, SystemClock().now, None),
        SystemClock(),
        partial(str, _ZONE),
        partial(str, locale),
    )


def _schedule(settings: Settings, prompt: str, cron: str) -> ScheduleOut:
    RunStore(settings.database_path).initialize()
    spec = ScheduleSpec(prompt=prompt, kind="cron", cron=cron, timezone=_ZONE, enabled=False)
    return ScheduleStore(settings.database_path).create(spec, _NOW)


def test_a_new_install_gets_the_starter_once_in_its_language(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, "tr-TR")
    for minute in range(3):
        generation.daily(_NOW + timedelta(minutes=minute))
    generation.daily(_NOW + timedelta(days=1))

    ideas = generation.store.list_open()
    assert [idea.spec for idea in ideas] == [morning_summary_idea("tr-TR")]
    assert ideas[0].timezone == _ZONE
    assert ideas[0].spec.kind == "schedule" and ideas[0].spec.cron == MORNING_SUMMARY_CRON
    assert ideas[0].spec.title == "Sabah özeti"
    assert morning_summary_idea("en_US").title == "Morning summary"


def test_a_dismissed_starter_stays_away_in_any_language(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, "tr-TR")
    generation.daily(_NOW)
    (offered,) = generation.store.list_open()
    assert generation.store.dismiss(offered.id) is not None

    english = _generation(settings, "en-US")
    english.daily(_NOW + timedelta(days=1))
    assert english.store.list_open() == []


def test_an_accepted_starter_is_not_offered_again(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, "en-US")
    generation.daily(_NOW)
    taken = generation.store.take(generation.store.list_open()[0].id)
    assert taken is not None and taken.spec.kind == "schedule"
    _ = _schedule(settings, taken.spec.prompt, taken.spec.cron)

    generation.daily(_NOW + timedelta(days=1))
    assert generation.store.list_open() == []


def test_a_similar_owner_schedule_keeps_the_starter_away(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    _ = _schedule(settings, "Her sabah bana kısa bir haber ÖZETİ ver", "0 7 * * 1-5")
    generation = _generation(settings, "tr-TR")
    generation.daily(_NOW)
    assert generation.store.list_open() == []


@pytest.mark.parametrize(
    ("prompt", "cron", "similar"),
    [
        ("Morning brief: calendar and mail", "15 8 * * *", True),
        ("Günün özetini çıkar", "0 9,18 * * *", True),
        ("Summarize the day", "0 21 * * *", False),
        ("Water the plants", "30 8 * * *", False),
        ("Monthly summary", "0 8 1 * *", False),
    ],
)
def test_similar_means_a_daily_morning_summary(
    tmp_path: Path, prompt: str, cron: str, similar: bool
) -> None:
    schedule = _schedule(Settings(data_dir=tmp_path), prompt, cron)
    assert has_morning_summary([schedule]) is similar
