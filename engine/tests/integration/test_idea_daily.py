"""A daily run is tool-free, visible, and not replayed after restart."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import cast

import pytest

from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import RUN_LIMITS, RunLauncher
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.ideas.routine import morning_summary_idea
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import GoalStore


class _Provider:
    count = 0
    system_prompt = ""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.count += 1
        self.system_prompt = system_prompt
        assert mcp is None
        yield TextDelta(
            '[{"kind":"chat","title":"One","why":"Useful.","prompt":"One"},'
            '{"kind":"chat","title":"Two","why":"Useful.","prompt":"Two"},'
            '{"kind":"chat","title":"Three","why":"Useful.","prompt":"Three"}]'
        )
        yield Done()


def _ready() -> None:
    raise AssertionError("an ideas run must not check desktop access")


def _generation(settings: Settings, provider: _Provider, zone: str) -> IdeaGeneration:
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
            provider,
            _ready,
            None,
            broker,
            RUN_LIMITS,
            SystemClock().now,
            None,
            disabled_keep_awake(),
        ),
        SystemClock(),
        partial(str, zone),
        partial(str, "tr-TR"),
    )


def test_daily_runs_at_nine_in_the_owner_zone(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = _Provider()
    generation = _generation(settings, provider, "Europe/Istanbul")
    _ = (tmp_path / "MEMORY.md").write_text("The owner hosts a book club.", encoding="utf-8")
    nine_in_istanbul = datetime(2026, 12, 10, 6, tzinfo=UTC)

    async def check() -> None:
        assert await generation.start(nine_in_istanbul - timedelta(seconds=1), False) is None
        key = await generation.start(nine_in_istanbul, False)
        assert key is not None
        await asyncio.gather(*generation.launcher.tasks)
        assert generation.store.allowance().last_attempt == datetime(2026, 12, 10).date()
        # 23:30 UTC is already 11 December, 02:30, in Istanbul: before nine.
        assert await generation.start(datetime(2026, 12, 10, 23, 30, tzinfo=UTC), False) is None
        assert await generation.start(datetime(2026, 12, 11, 6, tzinfo=UTC), False) is not None
        await asyncio.gather(*generation.launcher.tasks)

    asyncio.run(check())
    assert provider.count == 2
    assert "Time zone: Europe/Istanbul (UTC+03:00)" in provider.system_prompt
    assert "Locale: tr-TR" in provider.system_prompt
    assert "in the owner's local time\nzone named in <context>" in provider.system_prompt
    assert {idea.timezone for idea in generation.store.list_open()} == {"Europe/Istanbul"}


def test_daily_uses_one_persisted_slot(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = _Provider()
    generation = _generation(settings, provider, "Etc/UTC")
    now = datetime(2026, 12, 10, 9, tzinfo=UTC)

    async def check() -> None:
        assert await generation.start(now, False) is None  # No goals or personal memory yet.
        _ = (tmp_path / "MEMORY.md").write_text("The owner hosts a book club.", encoding="utf-8")
        assert await generation.start(now - timedelta(seconds=1), False) is None
        key = await generation.start(now, False)
        assert key is not None
        await asyncio.gather(*generation.launcher.tasks)
        run = RunStore(settings.database_path).get_run(key)
        assert run is not None and run.status == "done"
        assert len(generation.store.list_open()) == 3
        assert await generation.start(now + timedelta(hours=1), False) is None
        restarted = _generation(settings, provider, "Etc/UTC")
        assert await restarted.start(now + timedelta(hours=2), False) is None
        assert provider.count == 1
        assert await restarted.start(now + timedelta(days=1), False) is not None
        await asyncio.gather(*restarted.launcher.tasks)
        assert provider.count == 2

    asyncio.run(check())


def test_a_failed_daily_attempt_is_logged_once_a_day(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = _Provider()
    generation = _generation(settings, provider, "Etc/UTC")
    memory = tmp_path / "MEMORY.md"
    memory.unlink()
    memory.mkdir()  # Every read fails with its path in the message.
    now = datetime(2026, 12, 10, 9, tzinfo=UTC)

    with caplog.at_level(logging.WARNING, logger="maxd.api.idea_generation"):
        for minute in range(39):
            asyncio.run(generation.daily(now + timedelta(minutes=minute)))

    assert provider.count == 0
    # Only the built-in morning summary starter, which needs no memory.
    assert [idea.spec for idea in generation.store.list_open()] == [morning_summary_idea("tr-TR")]
    records = [
        record for record in caplog.records if record.getMessage() == "idea_daily_unavailable"
    ]
    assert len(records) == 1
    exc_info = records[0].exc_info
    assert exc_info is not None
    assert str(memory) in str(exc_info[1])


def test_the_daily_check_and_the_ideas_job_write_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reserve, offer and add fsync the idea file and the allowance reads it;
    none may run on the loop."""
    seen: list[tuple[str, bool]] = []

    def spy(name: str, original: Callable[..., object]) -> Callable[..., object]:
        def call(*args: object) -> object:
            try:
                _ = asyncio.get_running_loop()
            except RuntimeError:
                seen.append((name, False))
            else:
                seen.append((name, True))
            return original(*args)

        return call

    for name in ("allowance", "reserve", "offer", "add"):
        original = cast(Callable[..., object], getattr(IdeaStore, name))
        monkeypatch.setattr(IdeaStore, name, spy(name, original))
    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, _Provider(), "Etc/UTC")
    _ = (tmp_path / "MEMORY.md").write_text("The owner hosts a book club.", encoding="utf-8")

    async def check() -> None:
        await generation.daily(datetime(2026, 12, 10, 9, tzinfo=UTC))
        await asyncio.gather(*generation.launcher.tasks)

    asyncio.run(check())
    assert {name for name, _ in seen} == {"allowance", "reserve", "offer", "add"}
    assert [entry for entry in seen if entry[1]] == []


def test_only_automatic_ideas_are_staged_for_delivery(tmp_path: Path) -> None:
    """Task 211: a manual refresh and the starter never stage an owner alert."""
    from maxd.ideas.daily_push import DailyIdeaPush
    from maxd.ideas.delivery import IdeaDelivery, Outcome
    from maxd.ideas.push_settings import IdeaPushSettings
    from maxd.json_types import JsonObject
    from maxd.notify.sender import PushOptions
    from maxd.settings import PushEnvironment
    from maxd.store import DeviceTokenStore

    class NeverSend:
        async def send_strict(
            self, device_token: str, environment: PushEnvironment, options: PushOptions,
            payload: JsonObject,
        ) -> tuple[Outcome, int | None]:  # fmt: skip
            raise AssertionError("this test never dispatches APNs")

    settings = Settings(data_dir=tmp_path)
    generation = _generation(settings, _Provider(), "Etc/UTC")
    now = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
    _ = (tmp_path / "MEMORY.md").write_text("The owner hosts a book club.", encoding="utf-8")
    ledger = IdeaDelivery(settings.database_path)
    prefs = IdeaPushSettings(settings.database_path)
    prefs.set_enabled(True, now)
    generation.daily_push = DailyIdeaPush(
        generation.store, ledger, prefs, DeviceTokenStore(settings.database_path), NeverSend(),
        lambda: now, generation.zone, lambda: True,
    )  # fmt: skip

    async def check() -> None:
        assert await generation.offer_routine(now, "Etc/UTC")
        assert ledger.claim(generation.store, now, "Etc/UTC", True) is None
        assert await generation.start(now, False) is not None
        await asyncio.gather(*generation.launcher.tasks)
        assert ledger.claim(generation.store, now, "Etc/UTC", True) is not None
        for idea in generation.store.list_open():
            assert generation.store.take(idea.id, ()) is not None
        assert await generation.refresh(now + timedelta(days=1)) is not None
        await asyncio.gather(*generation.launcher.tasks)
        assert len(generation.store.list_open()) == 3
        assert ledger.claim(generation.store, now + timedelta(days=1), "Etc/UTC", True) is None

    asyncio.run(check())
