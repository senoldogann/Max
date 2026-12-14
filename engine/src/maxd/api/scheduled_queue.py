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

    A waiting slot is not claimed: its schedule's ``last_slot`` is unchanged,
    so a restart forgets nothing and the next scheduler tick offers it again.
    A repeat offer of a waiting schedule replaces its slot in place, keeping
    its turn, so an edited schedule starts from the latest snapshot. Chat
    runs never pass through here.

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
        self._running: set[str] = set()
        self._waiting: tuple[DueSlot, ...] = ()
        self._due_by_run: dict[str, DueSlot] = {}

    def _blocked(self) -> bool:
        """Whether no slot may start now: the launcher is busy, or the hold is on."""
        return self._paused() or self._holding()

    def offer(self, due: DueSlot) -> None:
        """Start ``due`` now when there is room and nothing waits, else queue it.

        A launch failure propagates to the caller, the scheduler's tick, which
        logs it per schedule.
        """
        if self._waiting or len(self._running) >= self._limit or self._blocked():
            self._waiting = wait_in_line(self._waiting, due)
            return
        self._start(due)

    def track(self, run_id: str, due: DueSlot | None = None) -> None:
        """Count an already-stored scheduled run against the cap.

        A run claimed from its home chat's queue after a restart was
        stored before the restart; tracking it at claim keeps the
        accounting (a slot is held from store to end) whole.
        """
        self._running.add(run_id)
        if due is not None:
            self._due_by_run[run_id] = due

    def take_due(self, run_id: str) -> DueSlot | None:
        """Replay only with this run's original slot, never a later slot or after recovery."""
        return self._due_by_run.pop(run_id, None)

    def ended(self, run_id: str) -> None:
        """Free the run's place, if it held one, and start the next waiting slot."""
        self._due_by_run.pop(run_id, None)
        if run_id in self._running:
            self._running.discard(run_id)
            self.drain()

    def drain(self) -> None:
        """Start waiting slots, oldest first, while there is room."""
        while self._waiting and len(self._running) < self._limit and not self._blocked():
            due, self._waiting = self._waiting[0], self._waiting[1:]
            try:
                self._start(due)
            except Exception:
                # Same contract as the scheduler's tick: one schedule failing to
                # start is logged with its id and must not strand the others.
                logger.exception("schedule_fire_failed", extra={"schedule_id": due.schedule.id})

    def _start(self, due: DueSlot) -> None:
        self._launch(due)
