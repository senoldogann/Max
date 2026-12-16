"""Own the exact short-lived desktop and browser input scopes Esc may stop."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from importlib import import_module
from typing import cast

from maxd.desktop.pointer_look import IDLE_SECONDS
from maxd.desktop.stop_tap import CoreLoop, Readiness, mac_escape_tap

type Receipt = tuple[int, tuple[str, ...]]
_BOUND: ContextVar[tuple[EscapeStop, str] | None] = ContextVar("esc_bound", default=None)
_LOG = logging.getLogger(__name__)


class EscapeStop:
    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._condition = threading.Condition()
        self._generation = 0
        self._input: dict[object, str | None] = {}
        self._pointer: tuple[Callable[[], str | None], float] | None = None
        self._closing = False
        self._refresh = False
        self._native_armed = False
        self._readiness: Readiness = "unavailable"

    def _changed(self) -> None:
        self._generation += 1
        self._condition.notify_all()

    def scope(self) -> Receipt:
        with self._condition:
            if self._closing or None in self._input.values():
                return self._generation, ()
            runs = {run: None for run in self._input.values() if run is not None}
            if self._pointer is not None:
                owner, until = self._pointer
                if self._clock() < until and (run := owner()) is not None:
                    runs[run] = None
            return self._generation, tuple(runs)

    def confirm(self, receipt: Receipt) -> bool:
        return bool(receipt[1]) and self.scope() == receipt

    def pointer(self, owner: Callable[[], str | None] | None) -> None:
        with self._condition:
            self._pointer = None if owner is None else (owner, self._clock() + IDLE_SECONDS)
            self._changed()

    def pointer_changed(self) -> None:
        with self._condition:
            self._changed()

    @contextmanager
    def input(self, run_id: str | None) -> Generator[None]:
        """A run's dispatch lease; None suspends capture for untagged CUA Esc."""
        key = object()
        with self._condition:
            self._input[key] = run_id
            self._changed()
        try:
            if run_id is None:
                with self._condition:
                    if not self._condition.wait_for(lambda: not self._native_armed, 0.1):
                        raise RuntimeError("The Esc monitor could not disarm for external input.")
            yield
        finally:
            with self._condition:
                del self._input[key]
                self._changed()

    def readiness(self) -> Readiness:
        with self._condition:
            if self._readiness == "needs_input_monitoring":
                self._refresh = True
                self._condition.notify_all()
            return self._readiness

    def _listen(self, deliver: Callable[[Receipt], object]) -> None:
        core = cast("CoreLoop", import_module("CoreFoundation"))
        receipt: Receipt = (0, ())

        def stop() -> None:
            deliver(receipt)

        def allowed() -> bool:
            return self.confirm(receipt)

        while not self._closing:
            with mac_escape_tap(stop) as tap:
                tap.guard = allowed
                while not self._closing:
                    self._readiness = tap.readiness
                    new = self.scope()
                    if new != receipt:
                        tap.set_armed(False)
                        receipt = new
                    with self._condition:
                        # Serialize native arm with the CUA suppression handshake.
                        active = self.confirm(receipt) and tap.readiness == "ready"
                        tap.set_armed(active)
                        self._native_armed = active and tap.readiness == "ready"
                        self._condition.notify_all()
                    if active:
                        core.CFRunLoopRunInMode(core.kCFRunLoopDefaultMode, 0.02, True)
                    else:
                        with self._condition:
                            self._condition.wait_for(
                                lambda: (
                                    self._closing
                                    or self._refresh
                                    or (tap.readiness == "ready" and bool(self.scope()[1]))
                                )
                            )
                            if self._refresh:
                                self._refresh = False
                                break

    @asynccontextmanager
    async def running(self, stop: Callable[[str], Awaitable[object]]) -> AsyncGenerator[None]:
        if sys.platform != "darwin":
            yield
            return
        loop = asyncio.get_running_loop()

        async def submit(run_id: str) -> None:
            try:
                await stop(run_id)
            except Exception:
                _LOG.exception("esc_stop_dispatch_failed")

        async with asyncio.TaskGroup() as tasks:

            def accepted(receipt: Receipt) -> None:
                if self.confirm(receipt):
                    for run_id in receipt[1]:
                        tasks.create_task(submit(run_id))

            def listen() -> None:
                try:
                    self._listen(lambda receipt: loop.call_soon_threadsafe(accepted, receipt))
                except Exception:
                    self._readiness = "unavailable"
                    _LOG.warning("esc_stop_unavailable")
                finally:
                    with self._condition:
                        self._native_armed = False
                        self._condition.notify_all()

            worker = threading.Thread(target=listen, name="esc-stop", daemon=True)
            worker.start()
            try:
                yield
            finally:
                with self._condition:
                    self._closing = True
                    self._condition.notify_all()
                await asyncio.to_thread(worker.join, 1)


@contextmanager
def bind_input(stop: EscapeStop | None, run_id: str) -> Generator[None]:
    token = _BOUND.set((stop, run_id) if stop is not None else None)
    try:
        yield
    finally:
        _BOUND.reset(token)


def input_scope() -> AbstractContextManager[None]:
    bound = _BOUND.get()
    return nullcontext() if bound is None else bound[0].input(bound[1])


def silence_escape() -> AbstractContextManager[None]:
    bound = _BOUND.get()
    return nullcontext() if bound is None else bound[0].input(None)


bound_input = _BOUND.get
