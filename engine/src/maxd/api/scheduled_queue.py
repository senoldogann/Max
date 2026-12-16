"""Hold schedule work beyond the concurrency cap and start it as runs end.

Two kinds of work wait here: a due cron/one-off slot, and a signed
hook call that asked for its schedule to run now. They share the cap,
so a hook cannot jump past eligible waiting slots or push the Mac
past the scheduled concurrency limit.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4

from maxd.schedules.due import DueSlot
from maxd.store.scheduled_resumes import QueuedManualResume, ScheduledQueueRows

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class HookCall:
    """One admitted hook call waiting for (or holding) its run.

    The payload rides in memory only: a hook call still waiting when
    maxd stops is lost, unlike a due slot, which the scheduler offers
    again after a restart because its slot was never consumed. The
    caller got a 202 either way, so the queue keeps the wait short by
    sharing the scheduled cap instead of adding a second one. The
    outcome fields are how the route that offered the call learns
    whether it started at once.
    """

    schedule_id: str
    payload: str
    key: str = field(default_factory=lambda: uuid4().hex)
    outcome: Literal["waiting", "started", "dropped"] = "waiting"
    run_id: str | None = None
    conversation_id: str | None = None

    @property
    def queue_key(self) -> str:
        # Every hook call is its own work: two calls for one schedule
        # carry different payloads and must not replace each other the
        # way a newer offer of a due slot replaces the older snapshot.
        return f"hook:{self.key}"


@dataclass(slots=True)
class RunNowCall:
    """One owner Run now request waiting for (or holding) its run.

    Like a hook call it claims no slot: the schedule's own timing is
    untouched. The route learns from the outcome whether it started at
    once and names the stored run.
    """

    schedule_id: str
    key: str = field(default_factory=lambda: uuid4().hex)
    outcome: Literal["waiting", "started", "dropped"] = "waiting"
    run_id: str | None = None
    conversation_id: str | None = None

    @property
    def queue_key(self) -> str:
        # Every Run now is its own work: two taps start two runs in turn.
        return f"run_now:{self.key}"


type QueueItem = DueSlot | HookCall | RunNowCall | QueuedManualResume


class ScheduledQueue:
    """At most ``limit`` scheduled runs in flight; the rest wait in order.

    One run per schedule: work due while its schedule's previous run
    is still in flight waits like work behind a full queue, and a
    waiting item never holds back a later item whose schedule is
    free. A waiting slot is not claimed: its schedule's ``last_slot``
    is unchanged, so a restart forgets nothing and the next scheduler
    tick offers it again. A repeat offer of a waiting schedule
    replaces its slot in place, keeping its turn, so an edited
    schedule starts from the latest snapshot. Hook calls never
    replace anything. Chat runs never pass through here.

    The launch callable reserves a started run's place itself, once
    its row is stored and before anything can end it (``track``), and
    the place is freed by ``ended`` when that run ends. Registering
    the returned id here instead would resurrect the place of a run
    whose start already failed and ended inside the launch, leaking
    it for the life of the process.

    ``holding`` is the scheduler-wide hold, read fresh on every decision:
    a run ending while the hold is on must not start the item that waited
    behind it (task 448, review 400 item 1). A hook call waits out the
    hold in line like a due slot; releasing the hold drains the queue.
    """

    def __init__(
        self,
        limit: int,
        launch: Callable[[QueueItem], str | None],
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
        self._waiting: tuple[QueueItem, ...] = ()
        self._due_by_run: dict[str, DueSlot] = {}

    def _blocked(self) -> bool:
        """Whether no item may start now: the launcher is busy, or the hold is on."""
        return self._paused() or self._holding()

    def offer(self, item: QueueItem) -> None:
        """Start ``item`` now when there is room and nothing eligible waits.

        Otherwise it queues: behind a full queue, while blocked,
        behind an eligible waiting item, or behind its own schedule's
        run in flight. A launch failure of an item started at once
        propagates to the caller, the scheduler's tick or the hook
        route, which logs it per schedule.
        """
        if (
            self._blocked()
            or len(self._running) >= self._limit
            or self._schedule_running(item.schedule_id)
            or any(not self._schedule_running(waiting.schedule_id) for waiting in self._waiting)
        ):
            self._waiting = self._wait_in_line(item)
            self.drain()
            return
        self._start(item)

    def offer_resume(self, resume: QueuedManualResume) -> None:
        """Queue a durable resume until a place is available, once per id."""
        if resume.run_id not in self._running:
            self._waiting = self._wait_in_line(resume)
            self.drain()

    def restore(self, rows: ScheduledQueueRows, held: frozenset[str]) -> None:
        """Recover older scheduled reservations before admitting manual resumes."""
        resumes, reserved = rows
        for run_id, schedule_id in reserved:
            self.track(run_id, schedule_id=schedule_id)
        for resume in resumes:
            if resume.conversation_id not in held:
                self.offer_resume(resume)

    def reservations(self) -> tuple[str, ...]:
        """Snapshot scheduled run ids on-loop before sending a claim to a worker."""
        return tuple(self._running)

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
        """Free the run's place, if it held one, and start the next waiting item."""
        self._due_by_run.pop(run_id, None)
        self._waiting = tuple(
            item
            for item in self._waiting
            if not isinstance(item, QueuedManualResume) or item.run_id != run_id
        )
        if self._running.pop(run_id, "absent") != "absent":
            self.drain()

    def drain(self) -> None:
        """Start waiting items, oldest eligible first, while there is room.

        An item whose schedule already has a run in flight stays
        waiting in place; later items of other schedules may pass it.
        """
        while len(self._running) < self._limit and not self._blocked():
            eligible = next(
                (item for item in self._waiting if not self._schedule_running(item.schedule_id)),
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
                    "schedule_fire_failed", extra={"schedule_id": eligible.schedule_id}
                )

    def take_waiting(self) -> tuple[DueSlot, ...]:
        """Remove and return every waiting slot, in slot order.

        Stop everything records each one as skipped instead of letting
        the resume after it start them. A waiting hook call claims no
        slot, so there is nothing to record: it is dropped instead.
        """
        waiting = self._waiting
        # These already have run ids. The normal Stop snapshot owns them.
        self._waiting = tuple(item for item in waiting if isinstance(item, QueuedManualResume))
        for item in waiting:
            if isinstance(item, (HookCall, RunNowCall)):
                item.outcome = "dropped"
        return tuple(item for item in waiting if isinstance(item, DueSlot))

    def _schedule_running(self, schedule_id: str) -> bool:
        return schedule_id in self._running.values()

    def _wait_in_line(self, item: QueueItem) -> tuple[QueueItem, ...]:
        if any(waiting.queue_key == item.queue_key for waiting in self._waiting):
            return tuple(
                item if waiting.queue_key == item.queue_key else waiting
                for waiting in self._waiting
            )
        return (*self._waiting, item)

    def _start(self, item: QueueItem) -> None:
        self._launch(item)
