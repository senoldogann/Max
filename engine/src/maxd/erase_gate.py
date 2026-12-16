"""The erase gate: nothing starts a run or Chrome while the owner's erase runs.

The erase route raises it before it stops the runs and lowers it once the
erase is settled (recheck-386-r2, fix 1). The run launcher pauses its queues
and refuses new runs while it is up; the browser service refuses to launch
Chrome, so no browser action or lesson reopens the profile about to go.
"""

import asyncio
import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager

from maxd.engine_closing import EngineErasing

logger = logging.getLogger(__name__)


class EraseGate:
    """A counted gate, used only on the event loop."""

    def __init__(self) -> None:
        self._depth = 0
        self._draft_sends = 0
        self._draft_sends_drained = asyncio.Event()
        self._draft_sends_drained.set()
        self._lowered: list[Callable[[], None]] = []

    @property
    def up(self) -> bool:
        return self._depth > 0

    def refuse(self) -> None:
        """Raise ``EngineErasing`` while an erase runs."""
        if self.up:
            raise EngineErasing

    def on_lowered(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` each time the last erase lowers the gate."""
        self._lowered.append(callback)

    @contextmanager
    def draft_send(self) -> Generator[None]:
        """Register a draft Send from before claim through settlement."""
        self.refuse()
        self._draft_sends += 1
        self._draft_sends_drained.clear()
        try:
            yield
        finally:
            self._draft_sends -= 1
            if self._draft_sends == 0:
                self._draft_sends_drained.set()

    async def drain_draft_sends(self) -> None:
        """Wait for registered Sends after raising the erase gate."""
        await self._draft_sends_drained.wait()

    @contextmanager
    def held(self) -> Generator[None]:
        self._depth += 1
        try:
            yield
        finally:
            self._depth -= 1
            if self._depth == 0:
                for callback in self._lowered:
                    try:
                        callback()
                    except Exception:
                        logger.exception("erase_gate_lowered_failed")
