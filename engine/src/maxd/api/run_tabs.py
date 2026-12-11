"""Close each run's browser tab when the run ends, off the run's own task."""

import asyncio
import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class RunTabs(Protocol):
    """The browser tabs of one run, closed when the run ends."""

    async def close_run(self, run_id: str) -> None: ...


class RunTabCloser:
    """Starts a tab close per ended run and waits for the open ones at shutdown."""

    def __init__(self, tabs: RunTabs | None) -> None:
        self._tabs = tabs
        self._tasks: set[asyncio.Task[None]] = set()

    def close(self, run_id: str) -> None:
        """Close the run's own tab; a tab held for the owner stays a bounded time."""
        if self._tabs is None:
            return
        task = asyncio.create_task(self._tabs.close_run(run_id))
        self._tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.warning("run_tab_close_failed", exc_info=error)

    async def drain(self) -> None:
        """Wait for every tab close already started; failures were logged."""
        if self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)
