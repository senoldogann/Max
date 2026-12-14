"""One run per schedule, and stop everything skips waiting slots (task 421).

Found by the state machine audit (task 409): two runs of one schedule
could be in flight at once (N-D-4), and a slot waiting behind the
scheduled concurrency limit started as a side effect of stop
everything resuming the queue (M24 part 2).
"""

import asyncio
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.api.run_limits import RunLimits
from maxd.schedules.due import DueSlot, due_slots
from maxd.schedules.models import ScheduleOut, SchedulePatch, ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.goals import ScheduleStore
from support.run_stop import HeldProvider, run_events, stop_launcher, stop_settings
from support.waits import HANG_GUARD_SECONDS


def _limits(scheduled_concurrency: int) -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=scheduled_concurrency,
        advance_retry_seconds=(0.0, 0.0, 0.0),
    )


def _next_slot(now: datetime) -> datetime:
    """The next quarter-hour at least half an hour out, a ``*/15`` slot."""
    base = now.replace(second=0, microsecond=0)
    return base - timedelta(minutes=base.minute % 15) + timedelta(minutes=45)


def _cron(settings: Settings, prompt: str, now: datetime) -> ScheduleOut:
    return ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt=prompt, kind="cron", cron="*/15 * * * *"),
        now,
    )


def _fresh(settings: Settings, schedule_id: str) -> ScheduleOut:
    schedule = ScheduleStore(settings.database_path).get(schedule_id)
    assert schedule is not None
    return schedule


def _schedule_runs(settings: Settings, schedule_id: str) -> list[str]:
    return [
        run.id
        for run in RunStore(settings.database_path).list_in_flight()
        if run.schedule_id == schedule_id
    ]


def test_a_schedule_with_a_run_in_flight_does_not_start_a_second(tmp_path: Path) -> None:
    """Task 421 (N-D-4): the next slot waits, keeping only its newest."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"held schedule"}, False, False)
        # Room for two: only the one-run-per-schedule rule can hold the
        # second slot back, not the concurrency limit.
        launcher = stop_launcher(settings, provider, _limits(2), None)
        now = datetime.now(UTC)
        slot = _next_slot(now)
        schedule = _cron(settings, "held schedule", now)
        try:
            launcher.scheduled(DueSlot(schedule, slot))
            await asyncio.wait_for(provider.started("held schedule").wait(), HANG_GUARD_SECONDS)
            # Two more slots come due while the first run is in flight;
            # neither starts a second run of the same schedule.
            for later in (slot + timedelta(minutes=15), slot + timedelta(minutes=30)):
                launcher.scheduled(DueSlot(_fresh(settings, schedule.id), later))
            assert provider.prompts == ["held schedule"]
            assert len(_schedule_runs(settings, schedule.id)) == 1

            provider.release("held schedule")
            # The waiting slot starts from the first run's done callback,
            # so wait for its stream rather than for the first task.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while len(provider.prompts) < 2:
                    await asyncio.sleep(0.01)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            # Only the newest waiting slot ran after the first finished.
            assert provider.prompts == ["held schedule", "held schedule"]
            assert _fresh(settings, schedule.id).last_slot == slot + timedelta(minutes=30)
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("edited", [False, True])
def test_stop_all_skips_a_slot_waiting_behind_the_concurrency_limit(
    tmp_path: Path, edited: bool
) -> None:
    """Task 421 (M24 part 2): the waiting slot is recorded as skipped,
    which consumes it; the schedule stays on and its later slot runs."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"scheduled one"}, False, False)
        launcher = stop_launcher(settings, provider, _limits(1), None)
        now = datetime.now(UTC)
        slot = _next_slot(now)
        one = _cron(settings, "scheduled one", now)
        two = _cron(settings, "scheduled two", now)
        try:
            launcher.scheduled(DueSlot(one, slot))
            await asyncio.wait_for(provider.started("scheduled one").wait(), HANG_GUARD_SECONDS)
            # The one scheduled place is taken, so this slot waits.
            launcher.scheduled(DueSlot(two, slot))
            # An edit while it waits must not let it slip past stop all.
            if edited:
                ScheduleStore(settings.database_path).patch(
                    two.id, SchedulePatch(prompt="scheduled two edited"), now
                )
            prompt = "scheduled two edited" if edited else "scheduled two"

            stopped = await launcher.stop_all()
            assert len(stopped) == 1
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            # Nothing started as a side effect of stopping.
            assert provider.prompts == ["scheduled one"]
            assert RunStore(settings.database_path).list_in_flight() == []

            skipped = _fresh(settings, two.id)
            assert skipped.enabled
            assert skipped.last_slot == slot
            # The next tick does not offer the consumed slot again.
            assert due_slots([skipped], slot + timedelta(minutes=1)) == []
            # The skip is recorded: one terminal run, stopped by the owner.
            with closing(connect(settings.database_path)) as db:
                rows = db.execute(
                    "SELECT id, status FROM runs WHERE schedule_id = ?", (two.id,)
                ).fetchall()
            assert len(rows) == 1
            assert rows[0][1] == "error"
            assert run_events(settings, rows[0][0]) == [("error", "interrupted")]

            # A later slot of the same schedule still runs.
            later = slot + timedelta(minutes=15)
            launcher.scheduled(DueSlot(_fresh(settings, two.id), later))
            await asyncio.wait_for(provider.completed(prompt).wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["scheduled one", prompt]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_waiting_slot_does_not_hold_back_other_schedules(tmp_path: Path) -> None:
    """Task 421 (N-D-4): a slot waiting on its own schedule's run keeps
    its place, but a later slot of a free schedule may pass it."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"held a", "held b"}, False, False)
        launcher = stop_launcher(settings, provider, _limits(2), None)
        now = datetime.now(UTC)
        slot = _next_slot(now)
        a = _cron(settings, "held a", now)
        b = _cron(settings, "held b", now)
        c = _cron(settings, "free c", now)
        try:
            launcher.scheduled(DueSlot(a, slot))
            launcher.scheduled(DueSlot(b, slot))
            await asyncio.wait_for(provider.started("held a").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.started("held b").wait(), HANG_GUARD_SECONDS)
            # A's next slot waits on A's run; C waits behind the full queue.
            launcher.scheduled(DueSlot(_fresh(settings, a.id), slot + timedelta(minutes=15)))
            launcher.scheduled(DueSlot(c, slot))
            # A and B run concurrently, so their start order is not
            # guaranteed; only the set is.
            assert sorted(provider.prompts) == ["held a", "held b"]

            # B ending frees a place: C starts, A's next slot still waits.
            provider.release("held b")
            await asyncio.wait_for(provider.completed("free c").wait(), HANG_GUARD_SECONDS)
            assert sorted(provider.prompts[:2]) == ["held a", "held b"]
            assert provider.prompts[2] == "free c"
            assert len(_schedule_runs(settings, a.id)) == 1
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_stop_all_skips_a_slot_waiting_on_its_own_schedule(tmp_path: Path) -> None:
    """Task 421 (M24 part 2): a slot waiting on its own schedule's run
    is waiting work too, so stop everything skips it as well."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"held schedule"}, False, False)
        launcher = stop_launcher(settings, provider, _limits(2), None)
        now = datetime.now(UTC)
        slot = _next_slot(now)
        schedule = _cron(settings, "held schedule", now)
        try:
            launcher.scheduled(DueSlot(schedule, slot))
            await asyncio.wait_for(provider.started("held schedule").wait(), HANG_GUARD_SECONDS)
            later = slot + timedelta(minutes=15)
            launcher.scheduled(DueSlot(_fresh(settings, schedule.id), later))

            stopped = await launcher.stop_all()
            assert len(stopped) == 1
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["held schedule"]
            skipped = _fresh(settings, schedule.id)
            assert skipped.enabled
            assert skipped.last_slot == later
            assert due_slots([skipped], later + timedelta(minutes=1)) == []
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
