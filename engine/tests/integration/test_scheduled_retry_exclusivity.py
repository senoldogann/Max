"""Task 723: a scheduled retry keeps the one-run-per-schedule rule.

Found in dot's audit (task 723, finding 3): a due retry fired while a
hook run for the same schedule was already in flight, because the retry
path checked only the scheduled concurrency cap and never the
per-schedule exclusivity the normal launch guard applies.
"""

import asyncio
from datetime import timedelta
from pathlib import Path

from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import Done, TextDelta
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_scheduled_retry, pending_retries
from support.run_resume import DUE, NOW, TurnProvider, launcher_for, runs_of, wait_idle
from support.waits import HANG_GUARD_SECONDS


def test_a_due_retry_waits_for_a_hook_run_of_the_same_schedule(tmp_path: Path) -> None:
    """dot's audit, task 723 finding 3: the retry ran beside the hook."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=DUE), NOW
        )
        record = enqueue(
            settings.database_path,
            MessageRun(
                None,
                schedule.prompt,
                schedule.provider,
                schedule.approval_mode,
                DueSlot(schedule, DUE),
                kind="scheduled",
            ),
        )
        assert record is not None
        RunStore(settings.database_path).interrupt_run(record.id, INTERRUPTED_MESSAGE)
        due = DUE - timedelta(seconds=1)  # already due on the launcher's pinned clock
        assert claim_scheduled_retry(settings.database_path, record.id, "note", due)

        # The hook run hangs; the retry's second turn would complete.
        provider = TurnProvider([None, [TextDelta("Checked on retry."), Done()]])
        launcher = launcher_for(settings, provider, retry_seconds=15)
        call = launcher.hook(schedule.id, "{}")
        assert call.outcome == "started" and call.run_id is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not provider.calls:
                await asyncio.sleep(0.01)

        # The retry is due while the hook runs: it must defer, claim intact.
        launcher.resume_queue()
        await asyncio.sleep(0.1)
        assert [status for _, status, _ in runs_of(settings)] == ["error", "running"]
        assert len(provider.calls) == 1
        assert [retry.original_run_id for retry in pending_retries(settings.database_path)] == [
            record.id
        ]

        # Once the hook ends, the deferred retry fires and completes.
        await launcher.stop(call.run_id, reason="owner")
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(runs_of(settings)) < 3 or runs_of(settings)[2][1] != "done":
                await asyncio.sleep(0.01)
        await wait_idle(launcher)
        assert [status for _, status, _ in runs_of(settings)] == ["error", "error", "done"]
        assert {schedule_id for _, _, schedule_id in runs_of(settings)} == {schedule.id}
        assert len(provider.calls) == 2
        assert pending_retries(settings.database_path) == []
        await launcher.close()

    asyncio.run(scenario())
