"""The one automatic retry of a cut-off scheduled run (task 333).

A scheduled run cut off by a restart, a provider error or the watchdog is
retried once, after the retry delay, only when it made no outward call and
is not itself a resume. With an outward call nothing retries on its own:
the owner resumes by hand and the note warns what may already have
happened. The claim is recorded in the store before any timer starts, so
a restart inside the delay re-arms it instead of losing or doubling it.
A due retry keeps the normal launch guard (task 723): it waits out the
scheduled concurrency cap and any run of its own schedule already in
flight, and its run is tracked from creation so later slot and hook work
for the schedule waits behind it in turn.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from maxd.store import RunStore
from maxd.store.run_resume import (
    PendingRetry,
    claim_scheduled_retry,
    create_retry_run,
    load_cut_off,
    pending_retries,
    scheduled_cut_off_candidates,
)
from maxd.store.scheduled_resumes import scheduled_queue_rows
from maxd.store.scheduled_retry_claims import release_hold_expiry_retries
from maxd.store.stop_scheduled_retries import automatic_retry_candidate, stop_scheduled_retries

logger = logging.getLogger(__name__)

#: How far back the startup scan looks for a scheduled run a restart cut
#: off. Recovery stamps the finish at restart, so this only excludes stale
#: failures that must not suddenly retry (for example from before an
#: upgrade shipped this feature).
STARTUP_SCAN_WINDOW = timedelta(hours=1)

#: Re-check delay while the launch guard defers a due retry (the cap is
#: full, or its schedule already has a run in flight); a run ending also
#: pokes the coordinator, so this is only a backstop.
_RECHECK_SECONDS = 5.0


class ScheduledRetry:
    """Claims, times and fires scheduled retries for one launcher."""

    def __init__(
        self,
        database_path: Path,
        provider: str,
        delay_seconds: float,
        scheduled_limit: int,
        advance: Callable[[str], None],
        track: Callable[[str, str], None],
        paused: Callable[[], bool],
        now: Callable[[], datetime],
        reservations: Callable[[], tuple[str, ...]],
    ) -> None:
        self._path = database_path
        self._provider = provider
        self._delay = delay_seconds
        self._limit = scheduled_limit
        self._advance = advance
        # Reserves the fired retry run's place in the scheduled queue
        # (run id, schedule id), as a launched slot's run is tracked.
        self._track = track
        self._paused = paused
        self._now = now
        self._reservations = reservations
        self._timers: dict[str, asyncio.Task[None]] = {}
        self._closed = False

    def startup(self) -> None:
        """Re-arm claimed retries and claim what a restart cut off."""
        try:
            release_hold_expiry_retries(self._path)
            for pending in pending_retries(self._path):
                self._arm(pending)
            since = self._now() - STARTUP_SCAN_WINDOW
            for run_id in scheduled_cut_off_candidates(self._path, since):
                if (retry := self._claim_if_eligible(run_id)) is not None:
                    self._arm(retry)
        except (sqlite3.Error, OSError, ValueError) as error:
            logger.error(
                "scheduled_retry_startup_failed",
                extra={"error_type": type(error).__name__},
                exc_info=error,
            )

    def run_ended(self, run_id: str, schedule_id: str | None) -> None:
        """A run finished: claim its retry if it qualifies, then fire dues."""
        if schedule_id is not None and (retry := self._claim_on_end(run_id)) is not None:
            self._arm(retry)
        self.poke()

    async def watchdog_ended(self, run_id: str) -> None:
        """Use normal eligibility off the loop, then arm only this run's timer."""
        retry = await asyncio.to_thread(self._claim_on_end, run_id)
        if retry is not None:
            self._arm(retry)

    def _claim_on_end(self, run_id: str) -> PendingRetry | None:
        try:
            return self._claim_if_eligible(run_id)
        except (sqlite3.Error, OSError, ValueError) as error:
            logger.error(
                "scheduled_retry_claim_failed",
                extra={"run_id": run_id, "error_type": type(error).__name__},
                exc_info=error,
            )
            return None

    def poke(self) -> None:
        """Fire every due pending retry the launch guard allows.

        The guard is the normal one (task 723): the scheduled
        concurrency cap, and one run per schedule. A retry due while
        a slot or hook run of its schedule is still in flight defers
        until that run ends (``run_ended`` pokes again; the re-check
        timer is the backstop), instead of running beside it. The
        in-flight set is read once and updated as retries fire, so
        two due retries of one schedule cannot both pass in one poke.
        """
        if self._closed or self._paused():
            return
        try:
            pending = pending_retries(self._path)
            if not pending:
                return
            manual, _ = scheduled_queue_rows(self._path)
            unreserved = {resume.run_id for resume in manual}.difference(self._reservations())
            in_flight = [
                run.schedule_id
                for run in RunStore(self._path).list_in_flight()
                if run.schedule_id is not None and run.id not in unreserved
            ]
        except (sqlite3.Error, OSError, ValueError) as error:
            logger.error(
                "scheduled_retry_read_failed",
                extra={"error_type": type(error).__name__},
                exc_info=error,
            )
            return
        for retry in pending:
            if retry.due_at > self._now():
                self._arm(retry)
            elif len(in_flight) < self._limit and retry.schedule_id not in in_flight:
                if self._fire(retry):
                    in_flight.append(retry.schedule_id)
            else:
                self._arm(retry, _RECHECK_SECONDS)

    async def spend_for_stop(self, snapshot_run_ids: tuple[str, ...]) -> None:
        """Spend all selected claims durably while Stop everything still pauses them."""
        cancelled = await asyncio.to_thread(
            stop_scheduled_retries, self._path, snapshot_run_ids, self._provider, self._now()
        )
        self.cancel_timers()
        for run_id in cancelled:
            logger.info(
                "scheduled_retry_cancelled",
                extra={"run_id": run_id, "reason": "owner_stopped"},
            )

    def rearm_pending(self) -> None:
        """Arm only unspent claims; do not start a run or resume a chat here."""
        if not self._closed and not self._paused():
            try:
                for retry in pending_retries(self._path):
                    self._arm(retry)
            except (sqlite3.Error, OSError, ValueError):
                logger.exception("scheduled_retry_read_failed")

    def cancel_timers(self) -> None:
        """Disarm timers without closing the coordinator for future slots."""
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()

    def close(self) -> None:
        """Cancel timers; claimed retries stay pending for the next start."""
        self._closed = True
        self.cancel_timers()

    def _claim_if_eligible(self, run_id: str) -> PendingRetry | None:
        cut_off = load_cut_off(self._path, run_id)
        if not automatic_retry_candidate(cut_off, self._provider):
            return None
        schedule_id = cut_off.run.schedule_id
        if schedule_id is None:
            raise ValueError(f"retry candidate {run_id} has no schedule id")
        due_at = self._now() + timedelta(seconds=self._delay)
        if claim_scheduled_retry(self._path, run_id, cut_off.note, due_at):
            logger.info(
                "scheduled_retry_claimed",
                extra={"run_id": run_id, "schedule_id": schedule_id},
            )
            return PendingRetry(run_id, cut_off.run.require_conversation_id(), schedule_id, due_at)
        return None

    def _fire(self, retry: PendingRetry) -> bool:
        """Create and advance the retry run; whether a run now exists."""
        timer = self._timers.pop(retry.original_run_id, None)
        if timer is not None and timer is not asyncio.current_task():
            timer.cancel()
        try:
            outcome, new_run_id = create_retry_run(self._path, retry.original_run_id)
        except (sqlite3.Error, OSError, ValueError) as error:
            logger.error(
                "scheduled_retry_create_failed",
                extra={"run_id": retry.original_run_id, "error_type": type(error).__name__},
                exc_info=error,
            )
            self._arm(retry, _RECHECK_SECONDS)
            return False
        if outcome == "skipped":
            # The chat moved on during the delay: re-running the old task
            # after newer work could duplicate it (review-491-r1).
            logger.info("scheduled_retry_skipped", extra={"run_id": retry.original_run_id})
            return False
        if new_run_id is None:
            return False
        logger.info(
            "scheduled_retry_started",
            extra={"run_id": retry.original_run_id, "new_run_id": new_run_id},
        )
        # Reserve the schedule's place before advancing, as a launched
        # slot does: the run may wait queued in its home chat (the
        # scheduler hold, a busy chat), and slot or hook work for the
        # schedule must wait behind it meanwhile (task 723). The claim
        # path tracks it again under the same id, which changes nothing.
        self._track(new_run_id, retry.schedule_id)
        self._advance(retry.conversation_id)
        return True

    def _arm(self, retry: PendingRetry, delay: float | None = None) -> None:
        if self._closed or self._paused() or retry.original_run_id in self._timers:
            return
        wait = delay if delay is not None else (retry.due_at - self._now()).total_seconds()
        timer = asyncio.create_task(self._wait(retry, max(wait, 0.0)))
        self._timers[retry.original_run_id] = timer

    async def _wait(self, retry: PendingRetry, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        self._timers.pop(retry.original_run_id, None)
        self.poke()
