"""Review 400, item 2: a slot must not fire after the hold request answered."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.schedules import scheduler as scheduling
from maxd.schedules.models import ScheduleSpec
from maxd.store import initialize_database
from maxd.store.goals import ScheduleStore

HANG_GUARD_SECONDS = 5.0


def test_builtin_checks_are_skipped_while_the_hold_is_on(tmp_path: Path) -> None:
    """Review 400, item 5: the hold pauses the built-in checks too."""

    async def scenario() -> None:
        db = tmp_path / "test.sqlite"
        initialize_database(db)
        store = ScheduleStore(db)
        store.set_scheduler_hold(True)
        builtin_calls = 0

        async def check_builtin(_now: datetime) -> None:
            nonlocal builtin_calls
            builtin_calls += 1

        class OnceClock:
            def __init__(self) -> None:
                self.sleeps = 0

            def now(self) -> datetime:
                return datetime(2026, 12, 10, 9, 0, 0, tzinfo=UTC)

            async def sleep(self, seconds: float) -> None:
                self.sleeps += 1
                await asyncio.Event().wait()

        clock = OnceClock()
        scheduler = scheduling.Scheduler(
            store,
            lambda due: pytest.fail(f"a slot fired under the hold: {due}"),
            clock,
            asyncio.Event(),
            check_builtin,
            failure_backoff_seconds=0.01,
        )
        task = asyncio.create_task(scheduler.run())
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while clock.sleeps < 1:
                    await asyncio.sleep(0.01)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        assert builtin_calls == 0

    asyncio.run(scenario())


def test_a_hold_set_during_the_builtin_check_keeps_the_slot_from_firing(
    tmp_path: Path,
) -> None:
    """The hold is read again inside the tick, right before firing."""

    async def scenario() -> None:
        db = tmp_path / "test.sqlite"
        initialize_database(db)
        store = ScheduleStore(db)
        store.create(
            ScheduleSpec(
                prompt="Summarize",
                kind="once",
                run_at=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
                approval_mode="full_auto",
            ),
            datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
        )
        fired: list[str] = []

        async def check_builtin(_now: datetime) -> None:
            # The owner sets the hold while this iteration awaits.
            store.set_scheduler_hold(True)

        class OnceClock:
            def __init__(self) -> None:
                self.sleeps = 0

            def now(self) -> datetime:
                return datetime(2026, 12, 10, 9, 0, 1, tzinfo=UTC)

            async def sleep(self, seconds: float) -> None:
                self.sleeps += 1
                await asyncio.Event().wait()

        clock = OnceClock()
        scheduler = scheduling.Scheduler(
            store,
            lambda due: fired.append(due.schedule.id),
            clock,
            asyncio.Event(),
            check_builtin,
            failure_backoff_seconds=0.01,
        )
        task = asyncio.create_task(scheduler.run())
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while clock.sleeps < 1:
                    await asyncio.sleep(0.01)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        assert store.scheduler_hold().paused is True
        assert fired == [], "a slot fired after the hold was set"
        assert store.scheduler_hold().paused is True

    asyncio.run(scenario())
