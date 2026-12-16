"""Run-state wiring for Live Activity delivery (task 617 layer 7).

Dormant: nothing constructs this yet; the notifier/service/run_launch
hooks are a later slice (protocols only here). Owns desired-run
meta/sequence, re-derives from event types only, ends orphan rows,
ticks while anything could change. Non-raising.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import replace
from typing import Protocol

from maxd.notify.live_activity import (
    END_DISMISSAL_SECONDS,
    LiveActivityState,
    derive_live_activity_state,
)
from maxd.notify.live_activity_delivery import ActivityTokenStore, LiveActivityDelivery
from maxd.notify.live_activity_plan import ActivityCandidate, RunOrigin, eligible
from maxd.providers.base import Error
from maxd.store.live_activity_tokens import LiveActivityRow
from maxd.store.runs import Run

logger = logging.getLogger(__name__)


class RunSource(Protocol):
    def get_run(self, run_id: str) -> Run | None: ...

    def event_types(self, run_id: str) -> Sequence[str]: ...

    def terminal_error(self, run_id: str) -> Error | None: ...


class WiringTokenStore(ActivityTokenStore, Protocol):
    def prune_inactive_activities(self) -> int: ...


class LiveActivityWiring:
    def __init__(
        self,
        delivery: LiveActivityDelivery,
        token_store: WiringTokenStore,
        run_store: RunSource,
        clock: Callable[[], int],
        *,
        tick_seconds: float = 5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._delivery = delivery
        self._tokens = token_store
        self._runs = run_store
        self._clock = clock
        self._tick_seconds = tick_seconds
        self._sleep = sleep
        self._desired: ActivityCandidate | None = None
        self._terminal_at: int | None = None
        self._sequence = 0
        #: Failed sweep ends, retried on the tick: (row, state, dismissal).
        self._orphans: dict[tuple[int, str], tuple[LiveActivityRow, LiveActivityState, int]] = {}
        self._pump_lock = asyncio.Lock()
        self._tick_task: asyncio.Task[None] | None = None

    def spawned(self, run: Run, kind: RunOrigin, owner_visible: bool) -> bool:
        """Register a spawn (starting is exact: no events yet); ineligible
        spawns change nothing and consume no sequence."""
        if not eligible(kind, owner_visible):
            return False
        if run.conversation_id is None:
            raise ValueError(
                f"eligible {kind} run has no conversation (run_id={run.id}); "
                "only a memory reflection run lacks one, and it is never eligible"
            )
        self._sequence += 1
        self._desired = ActivityCandidate(
            run.id,
            run.conversation_id,
            self._sequence,
            kind,
            owner_visible,
            LiveActivityState("starting"),
        )
        self._terminal_at = None
        self._delivery.observe(self._desired)
        return True

    def is_desired(self, run_id: str) -> bool:
        """True only for the desired run; unknown runs are never adopted
        (unknown sequence could resurrect a stale island)."""
        return self._desired is not None and self._desired.run_id == run_id

    def needs_pump(self) -> bool:
        if self._delivery.active or self._orphans:
            return True
        # Terminal grace: a late update-token upload still gets its end.
        return (
            self._terminal_at is not None
            and self._clock() - self._terminal_at < END_DISMISSAL_SECONDS
        )

    async def pump(self) -> None:
        """Refresh, end orphans, reconcile, retry sweep orphans."""
        async with self._pump_lock:
            for step in (
                self._refresh,
                self._end_orphans,
                self._delivery.reconcile,
                self._retry_orphans,
            ):
                try:
                    await step()
                except Exception as error:
                    self._log(error)

    async def startup_sweep(self) -> None:
        """End rows a previous process left; never raises. Inactive rows
        prune unsent, terminal runs end derived (15-min dismissal),
        gone/in-flight end stopped at once, failed ends retry on tick."""
        async with self._pump_lock:
            self._try(self._tokens.prune_inactive_activities)
            rows = self._try(lambda: list(self._tokens.activity_rows()))
            if rows is None:
                return
            for row in rows:
                if self.is_desired(row.run_id):
                    continue  # a spawn that beat the sweep owns its row
                try:
                    state, dismissal = self._sweep_state(row.run_id)
                except Exception as error:
                    self._log(error)
                    continue
                if not await self._delivery.end_row(row, state, dismissal):
                    self._orphans[(row.device_id, row.run_id)] = (row, state, dismissal)

    def start_tick(self) -> None:
        """Start the 5 s guarantee tick lazily; idempotent."""
        if self._tick_task is None or self._tick_task.done():
            self._tick_task = asyncio.create_task(self._tick())

    async def close(self) -> None:
        if self._tick_task is not None:
            self._tick_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._tick_task
            self._tick_task = None

    async def _tick(self) -> None:
        while True:
            await self._sleep(self._tick_seconds)
            if self.needs_pump():
                await self.pump()

    def _derive(self, run: Run) -> LiveActivityState:
        error = self._runs.terminal_error(run.id) if run.status == "error" else None
        return derive_live_activity_state(
            run.status,
            self._runs.event_types(run.id),
            error_code=error.code if error is not None else None,
        )

    async def _refresh(self) -> None:
        desired = self._desired
        if desired is None:
            return
        run = self._runs.get_run(desired.run_id)
        if run is None:  # pruned: compare-and-clear, pruned id mandatory
            self._delivery.observe(None, pruned_run_id=desired.run_id)
            self._desired = self._terminal_at = None
            return
        state = self._derive(run)
        if state.is_terminal and self._terminal_at is None:
            self._terminal_at = self._clock()
        self._desired = replace(desired, state=state)
        self._delivery.observe(self._desired)

    async def _end_orphans(self) -> None:
        """End a late-token row for the terminal desired run; ``end_row``
        refuses while a sent record owns it, so the normal end is safe."""
        desired = self._desired
        if desired is None or not desired.state.is_terminal:
            return
        for row in self._tokens.activity_rows():
            if row.run_id == desired.run_id:
                await self._delivery.end_row(row, desired.state, END_DISMISSAL_SECONDS)

    async def _retry_orphans(self) -> None:
        for key, (row, state, dismissal) in list(self._orphans.items()):
            live = {(r.device_id, r.run_id) for r in self._tokens.activity_rows()}
            if key not in live or await self._delivery.end_row(row, state, dismissal):
                del self._orphans[key]

    def _sweep_state(self, run_id: str) -> tuple[LiveActivityState, int]:
        run = self._runs.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            return self._derive(run), END_DISMISSAL_SECONDS
        return LiveActivityState("stopped"), 0

    def _try[T](self, read: Callable[[], T]) -> T | None:
        try:
            return read()
        except Exception as error:
            self._log(error)
            return None

    @staticmethod
    def _log(error: Exception) -> None:
        logger.warning("live_activity_wiring_failed", extra={"error": type(error).__name__})
