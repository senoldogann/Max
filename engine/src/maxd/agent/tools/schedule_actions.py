"""Run an eligible schedule recording ahead of its provider turn."""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_actions import ReplayRunner
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.schedule_replay import (
    Recording,
    ScheduleRecordings,
    observed,
    ready,
    schedule_fingerprint,
)
from maxd.schedules.due import DueSlot
from maxd.store.goals import ScheduleStore

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ScheduleAttempt:
    previous: Recording
    succeeded: bool

    def provider_note(self) -> str:
        if self.succeeded:
            return (
                "The engine replayed this firing's saved browser sequence before you started. "
                "Do not repeat any steps from the sequence. Inspect the current tab if needed "
                "to verify the result and tell the owner what happened."
            )
        return (
            "The engine stopped replaying this firing's saved browser sequence. Some steps "
            "may already have run. Inspect the current tab and verify what happened before "
            "doing anything else. Do not retry denied actions or repeat any submission "
            "unless you can establish that it did not occur."
        )


class ScheduledActions:
    def __init__(
        self,
        runner: ReplayRunner,
        trail: ReplayTrail,
        records: ScheduleRecordings,
        database: Path,
    ) -> None:
        self.runner = runner
        self.trail = trail
        self.records = records
        self.schedules = ScheduleStore(database)
        self._lock = asyncio.Lock()

    def _active(self, due: DueSlot, config: str) -> bool:
        current = self.schedules.get(due.schedule.id)
        return (
            current is not None
            and current.enabled
            and current.last_slot == due.at
            and schedule_fingerprint(current) == config
        )

    def _take(self, due: DueSlot, config: str) -> Recording | None:
        if not self._active(due, config):
            return None
        schedule_id = due.schedule.id
        record = self.records.read(schedule_id)
        if record is None or ready(record, config) is None:
            return None
        # A partial replay, crash or cancellation must not reuse the binding.
        self.records.clear(schedule_id)
        return record

    async def before(self, run: RunContext, due: DueSlot) -> ScheduleAttempt | None:
        if run.schedule_id != due.schedule.id or due.schedule.kind != "cron":
            return None
        config = schedule_fingerprint(due.schedule)
        try:
            async with self._lock:
                record = await asyncio.to_thread(self._take, due, config)
        except OSError:
            _LOG.warning("browser_schedule_recording_claim_failed")
            return None
        if record is None:
            return None
        values = record.recipe.from_goal(due.schedule.prompt)
        if values is None:
            return None
        # The replay runs outside dispatch_tool, so it waits out an owner
        # hold itself, before and after: the provider turn must not
        # start while the owner holds the run (task 597 review).
        control = self.runner.browser.owner_control
        await control.wait_until_free(run.run_id)
        result = await self.runner.replay(run, record.recipe, values)
        await control.wait_until_free(run.run_id)
        return ScheduleAttempt(record, not result.is_error)

    def _store_done(
        self,
        due: DueSlot,
        config: str,
        run_id: str,
        scope: str,
        attempt: ScheduleAttempt | None,
    ) -> None:
        if not self._active(due, config):
            return
        schedule_id = due.schedule.id
        if attempt is not None:
            if attempt.succeeded:
                self.records.write(schedule_id, attempt.previous)
            return
        entry = self.trail.latest(scope)
        recipe = entry.recipe() if entry is not None and entry.run_id == run_id else None
        if recipe is not None:
            before = self.records.read(schedule_id)
            self.records.write(schedule_id, observed(before, config, run_id, recipe))
        else:
            self.records.clear(schedule_id)

    async def done(
        self,
        run: RunContext,
        due: DueSlot,
        attempt: ScheduleAttempt | None,
    ) -> None:
        if run.schedule_id != due.schedule.id or due.schedule.kind != "cron":
            return
        try:
            async with self._lock:
                await asyncio.to_thread(
                    self._store_done,
                    due,
                    schedule_fingerprint(due.schedule),
                    run.run_id,
                    run.conversation_id,
                    attempt,
                )
        except OSError:
            _LOG.warning("browser_schedule_recording_write_failed")
