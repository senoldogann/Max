"""An event loop whose clock jumps ahead instead of sleeping.

Code under test that bounds a wait (``asyncio.timeout``, ``wait_for``, a
``deadline`` it compares with the loop's time) can be checked against that
bound exactly: whenever the loop has nothing ready and would sleep until its
next timer, the virtual clock moves to that timer at once. A bound of five
seconds then costs no real time, and how busy the machine is cannot change
how long the code under test appears to take.

Only for tests whose waits are all asyncio timers: a wait on a thread or a
real socket would see the clock run ahead of it.
"""

import asyncio
import selectors
from collections.abc import Coroutine
from typing import override


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0


class _JumpingSelector(selectors.SelectSelector):
    """Answers ready file descriptors at once; otherwise skips the sleep."""

    def __init__(self, clock: _Clock) -> None:
        super().__init__()
        self._clock = clock

    @override
    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        ready = super().select(0)
        if ready:
            return ready
        if timeout is None:
            # No timer is due: only a file descriptor (the loop's wake-up pipe) can end this.
            return super().select(None)
        self._clock.now += max(timeout, 0.0)
        return []


class VirtualClockLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self._virtual = _Clock()
        super().__init__(_JumpingSelector(self._virtual))

    @override
    def time(self) -> float:
        return self._virtual.now


class LoopTime:
    """Stands in for the ``time`` module where code reads ``time.monotonic()``,
    so its deadlines run on the same virtual clock as the loop's timers."""

    @staticmethod
    def monotonic() -> float:
        return asyncio.get_running_loop().time()


def run_on_virtual_clock[T](main: Coroutine[object, object, T]) -> T:
    """``asyncio.run`` on a :class:`VirtualClockLoop`."""
    with asyncio.Runner(loop_factory=VirtualClockLoop) as runner:
        return runner.run(main)
