"""Hold due schedule slots beyond the concurrency cap and start them as runs end."""

import logging
from collections.abc import Callable

from maxd.schedules.due import DueSlot, wait_in_line

logger = logging.getLogger(__name__)


class ScheduledQueue:
    """At most ``limit`` scheduled runs in flight; the rest wait in slot order.

    The launch callable reserves a started run's place itself, once
    its row is stored and before anything can end it (``track``), and
    the place is freed by ``ended`` when that run ends. Registering
    the returned id here instead would resurrect the place of a run
    whose start already failed and ended inside the launch, leaking
    it for the life of the process.

    One run per schedule: a slot due while its schedule's previous run
    is still in flight waits like a slot behind a full queue, keeping
    only its newest slot, and a waiting slot never holds back a later
    slot whose schedule is free. A waiting slot is not claimed: its
    schedule's ``last_slot`` is unchanged, so a restart forgets nothing
    and the next scheduler tick offers it again. A repeat offer of a
    waiting schedule replaces its slot in place, keeping its turn, so
    an edited schedule starts from the latest snapshot. Chat runs
    never pass through here.

    ``holding`` is the scheduler-wide hold, read fresh on every decision:
    a run ending while the hold is on must not start the slot that waited
    behind it (task 448, review 400 item 1).
    """

    def __init__(
        self,
        limit: int,
        launch: Callable[[DueSlot], str | None],
        paused: Callable[[], bool],
        holding: Callable[[], bool],
    ) -> None:
        self._limit = limit
        self._launch = launch
        self._paused = paused
        self._holding = holding
        # Run id to schedule id (None when a recovered run's schedule
        # is unknown), for the one-run-per-schedule rule.
        self._running: dict[str, str | None] = {}
        self._waiting: tuple[DueSlot, ...] = ()
        self._due_by_run: dict[str, DueSlot] = {}

    def _blocked(self) -> bool:
        """Whether no slot may start now: the launcher is busy, or the hold is on."""
        return self._paused() or self._holding()

    def offer(self, due: DueSlot) -> None:
        """Start ``due`` now when there is room and nothing eligible waits.

        Otherwise it queues: behind a full queue, while blocked, behind
        an eligible waiting slot, or behind its own schedule's run in
        flight. A launch failure of a slot started at once propagates
        to the caller, the scheduler's tick, which logs it per schedule.
        """
        if (
            self._blocked()
            or len(self._running) >= self._limit
            or self._schedule_running(due.schedule.id)
            or any(not self._schedule_running(item.schedule.id) for item in self._waiting)
        ):
            self._waiting = wait_in_line(self._waiting, due)
            self.drain()
            return
        self._start(due)

    def track(
        self, run_id: str, due: DueSlot | None = None, schedule_id: str | None = None
    ) -> None:
        """Count an already-stored scheduled run against the cap.

        A run claimed from its home chat's queue after a restart was
        stored before the restart; tracking it at claim keeps the
        accounting (a slot is held from store to end) whole. The
        schedule id is remembered for the one-run-per-schedule rule;
        a later track without one does not forget it.
        """
        known = due.schedule.id if due is not None else schedule_id
        if known is not None or run_id not in self._running:
            self._running[run_id] = known
        if due is not None:
            self._due_by_run[run_id] = due

    def take_due(self, run_id: str) -> DueSlot | None:
        """Replay only with this run's original slot, never a later slot or after recovery."""
        return self._due_by_run.pop(run_id, None)

    def ended(self, run_id: str) -> None:
        """Free the run's place, if it held one, and start the next waiting slot."""
        self._due_by_run.pop(run_id, None)
        if self._running.pop(run_id, "absent") != "absent":
            self.drain()

    def drain(self) -> None:
        """Start waiting slots, oldest eligible first, while there is room.

        A slot whose schedule already has a run in flight stays waiting
        in place; later slots of other schedules may pass it.
        """
        while len(self._running) < self._limit and not self._blocked():
            eligible = next(
                (item for item in self._waiting if not self._schedule_running(item.schedule.id)),
                None,
            )
            if eligible is None:
                return
            self._waiting = tuple(item for item in self._waiting if item is not eligible)
            try:
                self._start(eligible)
            except Exception:
                # Same contract as the scheduler's tick: one schedule failing to
                # start is logged with its id and must not strand the others.
                logger.exception(
                    "schedule_fire_failed", extra={"schedule_id": eligible.schedule.id}
                )

    def take_waiting(self) -> tuple[DueSlot, ...]:
        """Remove and return every waiting slot, in slot order.

        Stop everything records each one as skipped instead of letting
        the resume after it start them.
        """
        waiting, self._waiting = self._waiting, ()
        return waiting

    def _schedule_running(self, schedule_id: str) -> bool:
        return schedule_id in self._running.values()

    def _start(self, due: DueSlot) -> None:
        self._launch(due)
