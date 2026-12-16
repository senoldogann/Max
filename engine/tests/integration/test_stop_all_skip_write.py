"""Stop everything whose skip record of a waiting slot fails.

Task 785: only ``record_skipped_schedule``'s SQLite write is made to
fail; the launcher, queue, store and scheduled runs are real. Gates on
events, no sleeps.
"""

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch, run_stop_all
from maxd.api.run_limits import RunLimits
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import record_skipped_schedule
from support.run_stop import HeldProvider, stop_launcher, stop_settings
from support.waits import HANG_GUARD_SECONDS


class FailingSkipWrite:
    """``record_skipped_schedule`` raises a store error while ``failing``."""

    def __init__(self, monkeypatch: MonkeyPatch) -> None:
        self.failing = True
        self.calls = 0

        def wrapped(path: Path, due: DueSlot, code: str, message: str) -> bool:
            self.calls += 1
            if self.failing:
                raise sqlite3.OperationalError("disk I/O error")
            return record_skipped_schedule(path, due, code, message)

        monkeypatch.setattr(run_stop_all, "record_skipped_schedule", wrapped)


def _limits() -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=1,
        advance_retry_seconds=(3600.0, 3600.0, 3600.0),
    )


def _cron(prompt: str) -> ScheduleSpec:
    return ScheduleSpec(prompt=prompt, kind="cron", cron="0 * * * *", approval_mode="full_auto")


def test_a_failed_skip_write_never_runs_the_slot_after_stop(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Found by dot's audit of main d7a237a5 (task 785).

    With scheduled concurrency 1 and slot A running, slot B waits. Stop
    everything's skip record of B fails: the stop used to report normal
    completion and leave B unconsumed, so the scheduler's next offer of
    the same slot launched it. The stop now reports itself incomplete,
    every offer of B retries the skip instead of launching it, and once
    the write works B is consumed; B's next distinct slot still runs.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"slot a"}, False, False)
        launcher = stop_launcher(settings, provider, _limits(), None)
        schedules = ScheduleStore(settings.database_path)
        created = datetime.now(UTC) - timedelta(hours=3)
        slot = created + timedelta(hours=1)
        a = schedules.create(_cron("slot a"), created)
        b = schedules.create(_cron("slot b"), created)
        failing = FailingSkipWrite(monkeypatch)
        try:
            launcher.scheduled(DueSlot(a, slot))
            await asyncio.wait_for(provider.started("slot a").wait(), HANG_GUARD_SECONDS)
            launcher.scheduled(DueSlot(b, slot))

            with pytest.raises(run_launch.StopAllIncomplete) as raised:
                await launcher.stop_all()
            assert raised.value.run_ids == ()
            assert raised.value.schedule_ids == (b.id,)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)

            # The scheduler offers the unconsumed slot again: still held.
            launcher.scheduled(DueSlot(b, slot))
            assert failing.calls == 2
            assert provider.prompts == ["slot a"]
            assert not RunStore(settings.database_path).list_in_flight()

            # The write works again: the offer consumes B without running it.
            failing.failing = False
            launcher.scheduled(DueSlot(b, slot))
            consumed = schedules.get(b.id)
            assert consumed is not None and consumed.last_slot == slot
            assert not RunStore(settings.database_path).list_in_flight()

            # B's next distinct slot runs as usual.
            launcher.scheduled(DueSlot(consumed, slot + timedelta(hours=1)))
            await asyncio.wait_for(provider.completed("slot b").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["slot a", "slot b"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
