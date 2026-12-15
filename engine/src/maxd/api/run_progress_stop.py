"""End a run at once when the progress watchdog stops it (task 370).

The first verdict reaches this module's sink and the run ends through
``RunStopper.end``, like an owner stop: the task is cancelled (killing
the provider child, revoking the token) and the terminal event is written
once. A scheduled run's streak and push are the stopper's hook; a chat
run's push happens here, only when this stop wrote that event, since a
cancelled task never reaches ``execute_run``'s. Private runs never push.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from maxd.api.run_watchdogs import StopOutcome
from maxd.providers.base import Error
from maxd.store import RunStore

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

logger = logging.getLogger(__name__)


class NoProgressStop:
    """The sink a run's activity reports its stop verdict to, and its end."""

    def __init__(
        self,
        database_path: Path,
        end: Callable[[str, Error], Awaitable[StopOutcome]],
        notify: Callable[[], "PushNotifier | None"],
    ) -> None:
        self._database_path = database_path
        self._end = end
        self._notify = notify
        #: Ends still running (chat push included), for shutdown to gather;
        #: once it has, ``closed`` makes later verdicts start nothing.
        self.tasks: set[asyncio.Task[None]] = set()
        self.closed = False

    def sink(self, run_id: str, owner_visible: bool) -> Callable[[str], None]:
        """The ``stop_sink`` for one run; the verdict may land on another
        thread (an MCP request), so scheduling is thread-safe, never raises."""
        loop = asyncio.get_running_loop()

        def report(reason: str) -> None:
            try:
                loop.call_soon_threadsafe(self.schedule, run_id, owner_visible, reason)
            except Exception:
                logger.warning("run_no_progress_end_unavailable", extra={"run_id": run_id})

        return report

    def schedule(self, run_id: str, owner_visible: bool, reason: str) -> None:
        if self.closed:
            logger.warning("run_no_progress_end_unavailable", extra={"run_id": run_id})
            return
        task = asyncio.create_task(self._end_and_push(run_id, owner_visible, reason))
        self.tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[None]) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error("run_no_progress_end_failed", exc_info=error)

    async def _end_and_push(self, run_id: str, owner_visible: bool, reason: str) -> None:
        event = Error(code="no_progress", message=reason)
        outcome = await self._end(run_id, event)
        if outcome != "stopped" or not owner_visible:
            return
        try:
            store = RunStore(self._database_path)
            run = await asyncio.to_thread(store.get_run, run_id)
            if run is None or run.schedule_id is not None:
                return  # A scheduled run's streak and push are the stopper's hook.
            if await asyncio.to_thread(store.terminal_error, run_id) != event:
                return  # A joined stop wrote its own event; its treatment stands.
            notify = self._notify()
            if notify is not None:
                await notify.run_ended(run, event, "", True)
        except Exception as error:
            logger.warning("push_hook_failed", extra={"error": type(error).__name__}, exc_info=True)
