"""The browser sessions of the engine: one per mode, made on first use.

Ported from Dot's ``browser/pool.py`` at c72dfdb3e (task 554). The pool only
makes the session objects; a session's Chrome starts or attaches with the
first call that needs it, so switching modes needs no restart and the idle
mode costs nothing. Closing the pool closes every session it made.
"""

import asyncio
import logging
from collections.abc import Callable

from maxd.browser.driver import ChromeSession
from maxd.browser.modes import BrowserMode

logger = logging.getLogger(__name__)

type SessionFactory = Callable[[BrowserMode], ChromeSession]


class SessionPool:
    """One ``ChromeSession`` per browser mode, created lazily."""

    def __init__(
        self,
        factory: SessionFactory,
        first: ChromeSession | None = None,
        first_mode: BrowserMode | None = None,
    ) -> None:
        self._factory = factory
        self._sessions: dict[BrowserMode, ChromeSession] = {}
        if first is not None:
            self._sessions[first_mode or first.mode] = first

    def session_for(self, mode: BrowserMode) -> ChromeSession:
        """The session for ``mode``, made on first use and kept after."""
        found = self._sessions.get(mode)
        if found is None:
            found = self._factory(mode)
            self._sessions[mode] = found
        return found

    def peek(self, mode: BrowserMode) -> ChromeSession | None:
        """The session for ``mode`` if one was made, without making one."""
        return self._sessions.get(mode)

    def drop(self, mode: BrowserMode) -> ChromeSession | None:
        """Forget ``mode``'s session and return it; the caller closes it.

        Dropping the owner's session when Max leaves owner mode is what
        makes the next switch attach afresh, so Chrome asks Allow again
        per connection (task 554).
        """
        return self._sessions.pop(mode, None)

    def made(self) -> tuple[ChromeSession, ...]:
        """The sessions made so far, in mode order of first use."""
        return tuple(self._sessions.values())

    async def close(self) -> None:
        """Close every made session; one failing does not keep others open."""
        sessions = self.made()
        self._sessions.clear()
        results = await asyncio.gather(
            *(session.close() for session in sessions), return_exceptions=True
        )
        for session, result in zip(sessions, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning(
                    "browser_pool_close_failed",
                    extra={"mode": session.mode, "error": str(result)},
                )
