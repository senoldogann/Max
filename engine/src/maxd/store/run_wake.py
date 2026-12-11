"""Wake SSE readers when a run changes, instead of polling the store.

A streamed delta is persisted on a worker thread; the SSE readers wait
on the event loop. ``notify_run_changed`` is called after the commit by
every writer that can move a run (event append, claim, finish), and a
reader registers its waiter before it reads, so a change that lands
while it reads still wakes it. The registry is keyed by store path and
run id, so test stores never wake each other. A reader that misses a
wake (another process wrote) still re-reads on its fallback timeout.
"""

import asyncio
import threading
from pathlib import Path
from types import TracebackType

_lock = threading.Lock()
_waiters: dict[tuple[str, str], set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}


def _key(database_path: Path, run_id: str) -> tuple[str, str]:
    return str(database_path.resolve()), run_id


def notify_run_changed(database_path: Path, run_id: str) -> None:
    """Wake every reader waiting on this run; safe from any thread."""
    with _lock:
        waiters = list(_waiters.get(_key(database_path, run_id), ()))
    for loop, event in waiters:
        loop.call_soon_threadsafe(event.set)


class RunChangeWaiter:
    """One registered wake-up for a run, used as a context manager.

    Register before reading the store, then ``wait`` after the read:
    a commit in between sets the event, so the wait returns at once
    instead of sleeping through the new event.
    """

    def __init__(self, database_path: Path, run_id: str) -> None:
        self._key = _key(database_path, run_id)
        self._event = asyncio.Event()
        self._loop = asyncio.get_running_loop()

    def __enter__(self) -> "RunChangeWaiter":
        with _lock:
            _waiters.setdefault(self._key, set()).add((self._loop, self._event))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        with _lock:
            waiters = _waiters.get(self._key)
            if waiters is not None:
                waiters.discard((self._loop, self._event))
                if not waiters:
                    del _waiters[self._key]

    async def wait(self, timeout: float) -> None:
        """Sleep until the run changes or ``timeout`` passes (fallback)."""
        try:
            async with asyncio.timeout(timeout):
                await self._event.wait()
        except TimeoutError:
            pass
