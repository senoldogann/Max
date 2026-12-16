"""The built-in morning summary starter (task 285): offered once, never duplicated."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RUN_LIMITS, RunLauncher
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.ideas import store as idea_store
from maxd.ideas.models import ChatIdea
from maxd.ideas.routine import MORNING_SUMMARY_CRON, has_morning_summary, morning_summary_idea
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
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
        RunLauncher(
            settings,
            None,
            _ready,
            None,
            broker,
            RUN_LIMITS,
            SystemClock().now,
            None,
            disabled_keep_awake(),
        ),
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
        asyncio.run(generation.daily(_NOW + timedelta(minutes=minute)))
    asyncio.run(generation.daily(_NOW + timedelta(days=1)))

    ideas = generation.store.list_open()
    assert [idea.spec for idea in ideas] == [morning_summary_idea("tr-TR")]
    assert ideas[0].timezone == _ZONE
    assert ideas[0].spec.kind == "schedule" and ideas[0].spec.cron == MORNING_SUMMARY_CRON
    assert ideas[0].spec.title == "Sabah özeti"
    assert morning_summary_idea("en_US").title == "Morning summary"


def test_the_daily_starter_does_not_load_emoji_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 908: existing decoration is unrelated to the startup daily check."""
    generation = _generation(Settings(data_dir=tmp_path), "en-US")
    spec = ChatIdea(kind="chat", title="Tea", why="Good time.", prompt="Plan tea", emoji="🫖")
    assert generation.store.add([spec], _NOW, _ZONE)

    def unexpected(_path: Path) -> dict[str, str]:
        raise AssertionError("Only a decorated ideas path should read the emoji cache.")

    with monkeypatch.context() as patch:
        patch.setattr(idea_store, "_read_emoji_map", unexpected)
        asyncio.run(generation.daily(_NOW))

    assert [idea.spec.emoji for idea in generation.store.list_open()] == [None, "🫖"]


def test_a_dismissed_starter_stays_away_in_any_language(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, "tr-TR")
    asyncio.run(generation.daily(_NOW))
    (offered,) = generation.store.list_open()
    assert generation.store.dismiss(offered.id) is not None

    english = _generation(settings, "en-US")
    asyncio.run(english.daily(_NOW + timedelta(days=1)))
    assert english.store.list_open() == []


#: The Turkish why as it shipped before it took the curly apostrophe.
_OLD_TURKISH_WHY = "Güne her sabah 08:30'da kısa bir özetle başla."


def test_the_turkish_why_uses_the_curly_apostrophe() -> None:
    why = morning_summary_idea("tr-TR").why
    assert "08:30’da" in why and "'" not in why


@pytest.mark.parametrize("dismissed", [False, True])
def test_a_starter_seen_in_its_old_wording_is_never_offered_twice(
    tmp_path: Path, dismissed: bool
) -> None:
    settings = Settings(data_dir=tmp_path)
    store = IdeaStore(settings.data_dir / "ideas.json")
    old = morning_summary_idea("tr-TR").model_copy(update={"why": _OLD_TURKISH_WHY})
    assert store.offer(old, (old,), _NOW, _ZONE)
    (seen,) = store.list_open()
    if dismissed:
        assert store.dismiss(seen.id) is not None

    for locale in ("tr-TR", "en-US"):
        asyncio.run(_generation(settings, locale).daily(_NOW + timedelta(days=1)))
    assert store.list_open() == ([] if dismissed else [seen])


class _NoRuns:
    """The accept route needs a provider; accepting a schedule starts no run."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        raise AssertionError("accepting a schedule idea must not start a run")
        yield Done()


def test_an_accepted_starter_is_never_offered_again_even_after_its_schedule_is_deleted(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, "en-US")
    asyncio.run(generation.daily(_NOW))
    (offered,) = generation.store.list_open()

    app = create_app(settings, _NoRuns())
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )
    with client:
        accepted = client.post(f"/v1/ideas/{offered.id}/accept")
        assert accepted.status_code == 200 and accepted.json()["kind"] == "schedule"
        schedule_id = cast(str, accepted.json()["schedule_id"])
        assert client.delete(f"/v1/schedules/{schedule_id}").status_code == 204
    assert ScheduleStore(settings.database_path).list(None) == []

    for locale in ("en-US", "tr-TR"):
        asyncio.run(_generation(settings, locale).daily(_NOW + timedelta(days=1)))
    assert generation.store.list_open() == []


def test_a_similar_owner_schedule_keeps_the_starter_away(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    _ = _schedule(settings, "Her sabah bana kısa bir haber ÖZETİ ver", "0 7 * * 1-5")
    generation = _generation(settings, "tr-TR")
    asyncio.run(generation.daily(_NOW))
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
