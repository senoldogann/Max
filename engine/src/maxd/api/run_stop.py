"""End a stopped run exactly once, independently of whoever asked."""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from maxd.api.run_watchdogs import StopOutcome
from maxd.providers.base import Error
from maxd.store import Run, RunStore

logger = logging.getLogger(__name__)


class RunStopper:
    """One finalization per run, owned here rather than by a Stop request.

    The first stop for a run (owner, watchdog or kill switch) starts the
    finalization as its own task; overlapping stops join it and share its
    outcome, so a joined caller reports ``stopped`` when the run was stopped
    for the group, even though only the first caller's event was written.
    A stop that arrives after the finalization has finished starts a fresh
    one and reports ``finished`` for the already-terminal run, as before.

    Callers await the finalization through a shield: cancelling a Stop
    request (the client disconnects, the server shuts the request down)
    abandons only that caller, never the finalization, so the run still
    reaches exactly one durable terminal state and its queue still moves.
    The run task is cancelled once, by the finalization, so a second stop
    cannot land inside the run's cleanup while an event write is pending.
    """

    def __init__(
        self,
        database_path: Path,
        run_task: Callable[[str], asyncio.Task[None] | None],
        shutdown_cancelled: Callable[[asyncio.Task[None]], bool],
        close_tab: Callable[[str], None],
        advance: Callable[[str], None],
        watchdog_ended_schedule: Callable[[Run, Error], Awaitable[None]],
        release_queued_schedule: Callable[[str], None],
    ) -> None:
        self._database_path = database_path
        self._run_task = run_task
        self._shutdown_cancelled = shutdown_cancelled
        self._close_tab = close_tab
        self._advance = advance
        self._watchdog_ended_schedule = watchdog_ended_schedule
        self._release_queued_schedule = release_queued_schedule
        self._finalizations: dict[str, asyncio.Task[StopOutcome]] = {}

    async def end(self, run_id: str, event: Error) -> StopOutcome:
        """Stop ``run_id`` with ``event``, or join the stop already running.

        Registration is synchronous, before any await, so two stops that
        arrive together cannot both start a finalization; the first
        caller's event decides the terminal state.
        """
        finalization = self._finalizations.get(run_id)
        if finalization is None:
            finalization = asyncio.create_task(self._finalize(run_id, event))
            self._finalizations[run_id] = finalization
            finalization.add_done_callback(partial(self._done, run_id))
        return await asyncio.shield(finalization)

    def active(self) -> tuple[asyncio.Task[StopOutcome], ...]:
        """Every finalization still running, for shutdown to wait on."""
        return tuple(task for task in self._finalizations.values() if not task.done())

    def finalizing(self) -> frozenset[str]:
        """The runs whose finalization is still running."""
        return frozenset(run_id for run_id, task in self._finalizations.items() if not task.done())

    async def _finalize(self, run_id: str, event: Error) -> StopOutcome:
        """Cancel the run task once, then end the run once with ``event``.

        The run task is the only writer of natural terminal events, so
        once the cancelled task is dead its status is final: a run that
        finished while the stop was handled reports ``finished`` instead
        of growing a second terminal event. Cancelling the task also ends
        the provider stream, which kills the provider child process, and
        the tool token is revoked as the run unwinds. A user Stop and the
        watchdog share this path; only the terminal event differs.

        Whoever cancels the run task owns the queue advance: a cancelled
        task's done callback skips it, so once this finalization has
        awaited a task it advances the conversation whatever the terminal
        write returned. A second advance is safe, because claiming the
        next message refuses while another run of the conversation is
        running. A queued run with no task can still start while its
        terminal write is in flight, so the task is looked up again after
        the write and cancelled then, before this stop reports.
        """
        run_store = RunStore(self._database_path)
        run = await asyncio.to_thread(run_store.get_run, run_id)
        if run is None:
            return "unknown"
        if run.status in ("done", "error"):
            return "finished"
        task = self._run_task(run_id)
        if task is not None:
            await self._cancel_and_wait(task)
        else:
            # No live task to run the tab hook: close the run's tab here.
            self._close_tab(run_id)
        ended = await self._try_end(run_store, run_id, event)
        started = self._run_task(run_id) if task is None else None
        if started is not None:
            await self._cancel_and_wait(started)
        try:
            if (
                ended or task is not None or started is not None
            ) and run.conversation_id is not None:
                # A reflection run has no chat queue to advance.
                self._advance(run.conversation_id)
            if not ended:
                return "finished"
            if (
                event.code in ("timed_out", "no_progress", "owner_hold_expired")
                and run.schedule_id is not None
            ):
                await self._watchdog_ended_schedule(run, event)
            return "stopped"
        finally:
            # A queued schedule has no task callback to release its place.
            # Only the durable winner releases it, even if every Stop caller left.
            if ended and run.schedule_id is not None and task is None and started is None:
                self._release_queued_schedule(run.id)

    async def _cancel_and_wait(self, task: asyncio.Task[None]) -> None:
        """Cancel ``task`` unless shutdown already cancelled it.

        Who cancelled matters, not ``task.cancelling()``: that is also
        non-zero while an ``asyncio.timeout`` inside the run task is
        expiring, and skipping the cancel then would let the timeout
        uncancel itself and the run stream on, silently ignoring the
        stop. Only a cancel shutdown itself issued is already doing
        this stop's work; a second one could land inside the task's
        cleanup while a write is pending.
        """
        if not self._shutdown_cancelled(task):
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _try_end(self, run_store: RunStore, run_id: str, event: Error) -> bool:
        """Write the terminal event, retrying a store error once.

        A run left ``running`` with no task blocks its queue until a
        restart, so a transient store error gets one more try, at once
        and with no backoff, as ``end_crashed_run`` does. A second
        failure raises: the caller sees it, the failure is logged, and
        a later stop retries the whole finalization.

        The first try can commit and then raise; the retry then returns
        ``False`` for a run this stop did end. That is not a natural
        finish: when the retry returns ``False`` after a failed first
        try, the run's terminal event decides, and this finalization's
        own event (code and message) means it ended the run, so the caller
        still reports ``stopped`` and a watchdog end still feeds its streak.
        """
        try:
            return await asyncio.to_thread(run_store.try_end_run, run_id, event)
        except (sqlite3.Error, OSError) as error:
            logger.warning(
                "run_stop_terminal_retry",
                extra={"run_id": run_id, "error_type": type(error).__name__},
            )
        if await asyncio.to_thread(run_store.try_end_run, run_id, event):
            return True
        terminal = await asyncio.to_thread(run_store.terminal_error, run_id)
        # The whole event, not only its code: crash recovery also writes
        # ``interrupted``, with its own message, and that run was not
        # ended by this stop.
        return terminal == event

    def _done(self, run_id: str, finalization: asyncio.Task[StopOutcome]) -> None:
        if self._finalizations.get(run_id) is finalization:
            del self._finalizations[run_id]
        if not finalization.cancelled() and (error := finalization.exception()) is not None:
            # Every caller that was still waiting saw this failure; a caller
            # that had already disconnected did not, so leave a record. The
            # run stays in flight and a later stop retries the finalization.
            logger.error(
                "run_stop_finalization_failed",
                extra={"run_id": run_id},
                exc_info=error,
            )
