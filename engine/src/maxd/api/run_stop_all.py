"""Stop every in-flight run at once, for the launcher's stop everything.

Split out of ``run_launch`` (tasks 328 and 369) so that file stays under
the size rule; ``RunLauncher.stop_all`` delegates here.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

from maxd.api.run_watchdogs import StopOutcome
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.run_error_detail import STOPPED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.store import Run, RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import record_skipped_schedule

# The launcher's own logger: the split moved this code, not the name its
# records carry, and tests attach their handlers to ``run_launch.logger``.
logger = logging.getLogger("maxd.api.run_launch")


class StopAllIncomplete(Exception):
    """Stop-all stopped every run it could; these runs' stops failed, and
    these schedules' waiting slots could not be recorded as skipped."""

    def __init__(self, run_ids: tuple[str, ...], schedule_ids: tuple[str, ...]) -> None:
        parts = [f"{len(run_ids)} run(s) could not be stopped: {', '.join(run_ids)}"]
        if schedule_ids:
            parts.append(
                f"{len(schedule_ids)} waiting slot(s) could not be skipped: "
                + ", ".join(schedule_ids)
            )
        super().__init__("; ".join(parts))
        self.run_ids = run_ids
        self.schedule_ids = schedule_ids


class StopAll:
    """Owns the stop everything loops and the pause they put on the queues.

    ``stop`` ends one run as the owner's Stop does; ``hold`` and
    ``forget_held`` mark and unmark a waiting message whose stop failed
    (the chat queue keeps that set); ``cancel_advance`` drops a held
    chat's pending advance retry; ``resume_except`` resumes every chat
    but the held ones; ``take_waiting`` takes the scheduled slots still
    waiting their turn; ``retries`` spends automatic retry claims.
    """

    def __init__(
        self,
        database_path: Path,
        stop: Callable[[str], Awaitable[StopOutcome]],
        hold: Callable[[Run], None],
        forget_held: Callable[[Run], None],
        cancel_advance: Callable[[str], None],
        resume_except: Callable[[frozenset[str], int], None],
        take_waiting: Callable[[], tuple[DueSlot, ...]],
        retries: ScheduledRetry,
    ) -> None:
        self._database_path = database_path
        self._stop = stop
        self._hold = hold
        self._forget_held = forget_held
        self._cancel_advance = cancel_advance
        self._resume_except = resume_except
        self._take_waiting = take_waiting
        self._retries = retries
        self._stopping_all = 0
        self.admissions = asyncio.Lock()
        #: Every stop everything that has started, so background work that
        #: is not a run (the Mail reply sweep, task 612) can stop on one.
        self.started = 0
        #: Chats the last stop everything keeps held; None when its snapshot
        #: read failed, so no held set exists to resume around (task 587).
        self._held: frozenset[str] | None = frozenset()
        #: Waiting slots whose skip record failed, by schedule id: never
        #: launched, retried on each offer until consumed (task 785).
        self._unskipped: dict[str, DueSlot] = {}
        self.tasks: set[asyncio.Task[list[str]]] = set()

    @property
    def stopping(self) -> bool:
        """Whether a stop everything is running, which pauses the queues."""
        return self._stopping_all > 0

    @property
    def held_chats(self) -> frozenset[str] | None:
        """Chats the last stop everything keeps held, or None when it could not
        read its snapshot (recheck-386-r3)."""
        return self._held

    async def stop_all(self) -> list[str]:
        """Stop every in-flight run and return the stopped ids, oldest first.

        This ends runs; it does not pause schedules, so a stopped schedule
        still fires at its next slot. A scheduled slot still waiting its
        turn starts none of that: it is recorded as skipped, which
        consumes it, so the resume below and the next tick offer it no
        more, while its schedule stays on for later slots. A stop that
        fails does not end the loop: every other run is still stopped,
        including the waiting messages of a chat whose running run could
        not be stopped, the chats of the failed runs are not advanced
        (their queued messages belong to the stop), nor retried by an
        advance that was already waiting to retry, and one
        ``StopAllIncomplete`` names the failed runs at the end. A waiting
        message whose own end write failed too is remembered as held: it
        never starts afterwards, and the next advance of its chat (the
        owner's next message, a hand stop, the end retry) ends it instead
        of claiming it. A later stop of a failed run retries it and
        advances its chat.

        If reading the snapshot itself fails, nothing is stopped and
        this call resumes no chat and drains no scheduled slot: with
        no snapshot there is no held set to resume around, so resuming
        would start the very queued messages the owner asked to stop.
        Waiting scheduled slots and pending automatic retries are still
        recorded as skipped: that starts nothing. The pause still
        lifts, so the launcher is not wedged; the waiting messages stay
        waiting until the next advance (the owner's next message, a run
        ending) or the owner presses Stop everything again, and the read
        error reaches the caller.

        The loop is owned here, not by the request, and the caller awaits
        it through a shield, as a single stop's finalization is. The
        request is cancelled in one case, a shutdown: uvicorn cancels
        the requests still running after its two-second grace, then the
        lifespan closes this launcher. A client that disconnects or
        times out cancels nothing; the handler runs to its end and only
        the answer is lost. Cancelled inside the request, the loop left
        the rest of its snapshot running, its resume could start a
        waiting message of a chat it had not reached, and the messages
        still waiting started after the restart, against the owner's
        Stop everything. The clients do not retry this request (the Mac
        menu bar shows the error and refreshes its list; the iPhone's
        Stop everything card shows the failed count), so the remaining
        stops finish here and ``close`` waits for them. Cancelling abandons only the
        answer: a stop that fails afterwards is logged and nobody gets
        its error, and messages accepted after the snapshot start once
        the stops have finished, as after an uncancelled stop everything.
        """
        task = asyncio.create_task(self._stop_all_snapshot())
        self.tasks.add(task)
        task.add_done_callback(self._stop_all_done)
        return await asyncio.shield(task)

    def _stop_all_done(self, task: asyncio.Task[list[str]]) -> None:
        self.tasks.discard(task)
        if (
            not task.cancelled()
            and (error := task.exception()) is not None
            and not isinstance(error, StopAllIncomplete)
        ):
            # A caller that was still waiting saw this failure; one that
            # had already disconnected did not, so leave a record. The
            # failed runs of a StopAllIncomplete are already logged one
            # by one in the loop.
            logger.error("stop_all_failed", exc_info=error)

    async def _stop_all_snapshot(self) -> list[str]:
        stopped: list[str] = []
        failed: list[tuple[Run, Exception]] = []
        snapshot: list[Run] = []
        unskipped: tuple[str, ...] = ()
        snapshot_read = False
        self._stopping_all += 1
        self.started += 1
        try:
            # Include every earlier HTTP admission, even one whose
            # request was cancelled while waiting for the writer.
            async with self.admissions:
                snapshot = RunStore(self._database_path).list_in_flight()
            snapshot_read = True
            for run in snapshot:
                try:
                    outcome = await self._stop(run.id)
                except Exception as error:
                    logger.error("run_stop_all_failed", extra={"run_id": run.id}, exc_info=error)
                    failed.append((run, error))
                    if run.status == "queued":
                        self._hold(run)
                    continue
                self._forget_held(run)
                if outcome == "stopped":
                    stopped.append(run.id)
        finally:
            cleanup_finished = False
            try:
                # Still paused, so no waiting slot can start between
                # taking them and recording each one as skipped; slots
                # offered while the stops ran are waiting too by now.
                unskipped = self._skip_waiting_scheduled()
                # Joined watchdogs have settled, and the pause still keeps
                # their claims from firing. Spend pending claims even if the read failed.
                await self._retries.spend_for_stop(
                    tuple(run.id for run in snapshot if run.schedule_id is not None)
                )
                cleanup_finished = True
            finally:
                self._stopping_all -= 1
                if not snapshot_read or not cleanup_finished:
                    self._held = None
                    # A watchdog may have claimed while paused. Restore only
                    # timers, even when spending failed; never resume chats here.
                    self._retries.rearm_pending()
            # Only a snapshot that was read may resume the queue: a
            # failed read has no held set, and resuming around an
            # empty one would start the queued messages this stop
            # everything was asked to stop (task 587). Keep the held set for
            # the erase gate's lowered callback: a gate lowered after a
            # failed stop must not resume the chats it kept held
            # (recheck-386-r3).
            if snapshot_read:
                held = frozenset(
                    run.conversation_id for run, _ in failed if run.conversation_id is not None
                )
                self._held = held
                for conversation_id in held:
                    self._cancel_advance(conversation_id)
                self._resume_except(held, 1)
        if failed or unskipped:
            cause = failed[0][1] if failed else None
            run_ids = tuple(run.id for run, _ in failed)
            raise StopAllIncomplete(run_ids, unskipped) from cause
        return stopped

    def _skip_waiting_scheduled(self) -> tuple[str, ...]:
        """Record every waiting scheduled slot as skipped by the owner.

        Each record consumes its slot, so neither the resume after
        stop everything nor the next scheduler tick offers it again.
        One slot failing to record is logged and does not strand the
        others or the resume; it is held instead (``held_skip``) and
        its schedule id returned, so the stop reports itself incomplete
        rather than letting the next offer launch the slot (task 785).
        """
        unskipped: list[str] = []
        for due in self._take_waiting():
            if not self._try_skip(due):
                self._unskipped[due.schedule.id] = due
                unskipped.append(due.schedule.id)
        return tuple(unskipped)

    def held_skip(self, due: DueSlot) -> bool:
        """Whether ``due`` is a slot stop everything failed to skip.

        Such a slot never launches: each offer of it retries the skip
        record, and the hold lifts once a record consumes it. A distinct
        slot of the same schedule (the next cron slot, a rescheduled
        one-off) lifts the stale hold and is offered as usual. The hold
        lives in memory only (task 785).
        """
        held = self._unskipped.get(due.schedule.id)
        if held is None:
            return False
        if held.at != due.at:
            del self._unskipped[due.schedule.id]
            return False
        if self._try_skip(due):
            del self._unskipped[due.schedule.id]
        return True

    def _try_skip(self, due: DueSlot) -> bool:
        """Record ``due`` as skipped; False (logged) when the write failed."""
        try:
            recorded = record_skipped_schedule(
                self._database_path, due, "interrupted", STOPPED_MESSAGE
            )
            if not recorded:
                recorded = self._record_skip_fresh(due)
        except Exception:
            logger.exception("schedule_skip_failed", extra={"schedule_id": due.schedule.id})
            return False
        logger.info(
            "schedule_skipped_stop_all",
            extra={"schedule_id": due.schedule.id, "recorded": recorded},
        )
        return True

    def _record_skip_fresh(self, due: DueSlot) -> bool:
        """Record the skip against the schedule as it stands now.

        The waiting snapshot went stale while the slot waited, most
        often an edit; stop everything still skips that slot, so retry
        once with the fresh row. A schedule since disabled or deleted,
        a one-off rescheduled to another time, and a slot already
        spent need no record: none of them is offered again as it was.
        """
        fresh = ScheduleStore(self._database_path).get(due.schedule.id)
        if fresh is None or not fresh.enabled:
            return False
        if fresh.kind == "once":
            if fresh.run_at != due.at or fresh.last_slot == due.at:
                return False
        elif fresh.last_slot is not None and due.at <= fresh.last_slot:
            return False
        return record_skipped_schedule(
            self._database_path, DueSlot(fresh, due.at), "interrupted", STOPPED_MESSAGE
        )
