"""One ordered stream of off-loop timeline writes for a run."""

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import Future
from threading import Lock

from maxd.teardown import finish_teardown

logger = logging.getLogger(__name__)


async def _wait(write: Future[None]) -> None:
    if not write.done():
        await asyncio.shield(asyncio.wrap_future(write))


def _write_failed_during_cancel(error: BaseException) -> None:
    logger.warning("cancelled_step_write_failed", extra={"error": type(error).__name__})


class StepWrites:
    """Run-local writer order and drain; MCP callers are not the run task.

    Register before yielding, including across event loops. Disconnecting
    a caller cannot discard its write. Waiters use no executor thread.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._tail: Future[None] | None = None
        self._closed = False

    async def submit[**P](
        self, write: Callable[P, None], /, *args: P.args, **kwargs: P.kwargs
    ) -> None:
        with self._lock:
            if self._closed:
                return
            previous = self._tail
            done = self._tail = Future[None]()

        async def persist() -> None:
            try:
                if previous is not None:
                    await _wait(previous)
                await asyncio.to_thread(write, *args, **kwargs)
            finally:
                done.set_result(None)

        await finish_teardown(persist(), on_failure=_write_failed_during_cancel)

    async def close(self) -> None:
        with self._lock:
            self._closed = True
            last = self._tail
        if last is not None and not last.done():
            await finish_teardown(_wait(last))
