"""App lifespans use a fake clock and provider; no actual browser, Mac or model calls."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import cast

import pytest

from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.desktop.service import DesktopError
from maxd.providers.base import ChatMessage, Done, StreamEvent, TextDelta
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.goals import ScheduleStore


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


class FakeClock:
    def __init__(self, value: str) -> None:
        self.value = _time(value)
        self.delays: asyncio.Queue[float] = asyncio.Queue()
        self.tick: asyncio.Queue[None] = asyncio.Queue()

    def now(self) -> datetime:
        return self.value

    async def sleep(self, seconds: float) -> None:
        await self.delays.put(seconds)
        await self.tick.get()

    async def advance(self, value: str) -> None:
        self.value = _time(value)
        await self.tick.put(None)

    async def slept(self) -> float:
        async with asyncio.timeout(2):
            return await self.delays.get()


class RecordingProvider:
    def __init__(self) -> None:
        self.messages: list[list[ChatMessage]] = []

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str
    ) -> AsyncIterator[StreamEvent]:
        self.messages.append(messages)
        yield TextDelta("done")
        yield Done()


def _seed(settings: Settings, spec: ScheduleSpec) -> str:
    row = ScheduleStore(settings.database_path).create(spec)
    with closing(connect(settings.database_path)) as db, db:
        db.execute("UPDATE schedules SET created_at=? WHERE id=?", ("2026-12-10T08:00:00Z", row.id))
    return row.id


def _runs(settings: Settings) -> list[str]:
    with closing(connect(settings.database_path)) as db:
        return [cast(str, row[0]) for row in db.execute("SELECT id FROM runs ORDER BY rowid")]


def test_cron_fires_once_per_slot_even_across_app_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        schedule_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Summarize", kind="cron", cron="0 9 * * *", approval_mode="full_auto"
            ),
        )
        async with app.router.lifespan_context(app):
            assert await clock.slept() == 10.0
            assert _runs(settings) == []
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:00:01Z")
            assert await clock.slept() == 60.0
            assert len(_runs(settings)) == 1

        restarted = create_app(settings, provider)
        async with restarted.router.lifespan_context(restarted):
            assert await clock.slept() == 60.0
            assert len(_runs(settings)) == 1
            await clock.advance("2026-12-13T10:00:00Z")
            assert await clock.slept() == 60.0
            run_ids = _runs(settings)
            assert len(run_ids) == 2
            assert provider.messages == [[ChatMessage(role="user", text="Summarize")]] * 2
            store = RunStore(settings.database_path)
            runs = [store.get_run(run_id) for run_id in run_ids]
            assert all(
                run and run.schedule_id == schedule_id and run.status == "done" for run in runs
            )
            assert len({run.conversation_id for run in runs if run}) == 2
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == _time("2026-12-13T09:00:00Z")

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("provider_name", "mode", "needs_desktop", "message"),
    [
        ("opencode-go", "full_auto", False, "Schedule requires opencode-go"),
        ("claude-subscription", "ask_risky", False, "requires approvals"),
        ("claude-subscription", "full_auto", True, "Unlock the Mac"),
    ],
)
def test_blocked_schedule_records_error_without_calling_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider_name: str,
    mode: str,
    needs_desktop: bool,
    message: str,
) -> None:
    def locked() -> None:
        raise DesktopError("Unlock the Mac before using desktop controls.")

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        monkeypatch.setattr(app_factory, "require_desktop_ready", locked)
        app = create_app(settings, provider)
        schedule_id = _seed(
            settings,
            ScheduleSpec.model_validate(
                {
                    "prompt": "Tell me",
                    "kind": "once",
                    "run_at": clock.now(),
                    "provider": provider_name,
                    "approval_mode": mode,
                    "needs_desktop": needs_desktop,
                }
            ),
        )
        async with app.router.lifespan_context(app):
            await clock.slept()
            # Let the pending run write its terminal event.
            await asyncio.sleep(0)
            assert not provider.messages
            [run_id] = _runs(settings)
            store = RunStore(settings.database_path)
            run = store.get_run(run_id)
            assert run is not None and run.status == "error"
            assert run.provider == provider_name and run.approval_mode == mode
            assert run.schedule_id == schedule_id
            [event] = store.list_events(run_id, 0)
            assert event.type == "error" and message in str(event.data["message"])

    asyncio.run(scenario())
