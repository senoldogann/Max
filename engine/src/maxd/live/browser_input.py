"""The owner's input into a held run's page.

``BrowserInput`` is the input half of ``BrowserLiveHub`` in ``browser``:
one CDP session per held run, kept across batches so pointer moves do
not reopen it, dropped when the hold ends or the page stops answering.
The event-to-CDP mapping is pure and lives in ``remote_input``; this
adapter only resolves the session, reads the page's size in CSS pixels
and sends the calls in order. Nothing typed is stored or logged here:
a failure is logged by run id and error kind only, never with the
batch.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import cast

from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import BrowserDriverError, ChromeSession
from maxd.live.browser_cdp import cdp_call, cdp_send
from maxd.live.remote_input import (
    InputEvent,
    InputTally,
    MouseButton,
    cdp_calls,
    release_calls,
)

logger = logging.getLogger(__name__)

#: One batch, or one button release, gets this long on the page before
#: the input session is dropped as unanswering.
INPUT_TIMEOUT_SECONDS = 5.0


class InputUnavailable(Exception):
    """The held run's page cannot take input right now."""


class BrowserInput:
    """The per-run input CDP sessions, mixed into the hub."""

    # Provided by the hub: the session or its provider.
    _session: ChromeSession | Callable[[], Awaitable[ChromeSession]]

    def __init__(self) -> None:
        self._input_lock = asyncio.Lock()
        self._input_sessions: dict[str, CDPSession] = {}

    async def send_input(
        self, run_id: str, events: Sequence[InputEvent], tally: InputTally
    ) -> None:
        """Do ``events`` on the held run's page, in order.

        ``tally`` is the hold's tally before the batch (its buttons
        still down shape the mouse events). Raises
        ``InputUnavailable`` when the run has no page or the page stops
        answering; the batch may then be partly done, which the counts
        already recorded allow for.
        """
        async with self._input_lock:
            cdp = await self._input_session(run_id)
            try:
                async with asyncio.timeout(INPUT_TIMEOUT_SECONDS):
                    width, height = await self._page_size(cdp)
                    for method, params in cdp_calls(events, width, height, tally):
                        await cdp_send(cdp, method, params)
            except (PlaywrightError, TimeoutError, InputUnavailable) as error:
                await self._drop_input_session(run_id)
                logger.warning(
                    "live_input_failed",
                    extra={"run_id": run_id, "error": type(error).__name__},
                )
                raise InputUnavailable from error

    async def release_input(self, run_id: str, buttons: frozenset[MouseButton]) -> None:
        """Let go of buttons a hold left down, then drop its session.

        Best effort and bounded: the hold is over either way, and a
        page that no longer answers must not stall the hand-back.
        """
        async with self._input_lock:
            cdp = self._input_sessions.get(run_id)
            if cdp is not None and buttons:
                try:
                    async with asyncio.timeout(INPUT_TIMEOUT_SECONDS):
                        for method, params in release_calls(buttons):
                            await cdp_send(cdp, method, params)
                except (PlaywrightError, TimeoutError):
                    logger.warning("live_input_release_failed", extra={"run_id": run_id})
            await self._drop_input_session(run_id)

    async def hide_cursor(self, run_id: str) -> None:
        """The owner took control: no pointer and no badge on that tab (task 608).

        Best effort: a page that already went away has nothing to hide.
        """
        session = self._session
        if not isinstance(session, ChromeSession):
            try:
                session = await session()
            except (PlaywrightError, BrowserDriverError, RuntimeError):
                return
        try:
            await session.hide_cursor(run_id)
        except (PlaywrightError, BrowserDriverError):
            return

    async def close_input(self) -> None:
        """Drop every input session; the hub is closing."""
        async with self._input_lock:
            for run_id in list(self._input_sessions):
                await self._drop_input_session(run_id)

    async def _input_session(self, run_id: str) -> CDPSession:
        cdp = self._input_sessions.get(run_id)
        if cdp is not None:
            return cdp
        session = self._session
        if not isinstance(session, ChromeSession):
            session = await session()
        try:
            cdp = await session.new_cdp_session(run_id)
        except BrowserDriverError as error:
            raise InputUnavailable from error
        self._input_sessions[run_id] = cdp
        return cdp

    async def _drop_input_session(self, run_id: str) -> None:
        cdp = self._input_sessions.pop(run_id, None)
        if cdp is None:
            return
        try:
            async with asyncio.timeout(INPUT_TIMEOUT_SECONDS):
                await cdp.detach()
        except (PlaywrightError, TimeoutError):
            logger.warning("live_input_detach_failed", extra={"run_id": run_id})

    async def _page_size(self, cdp: CDPSession) -> tuple[float, float]:
        """The page's layout viewport in CSS pixels, from CDP layout
        metrics: the size the picture's fractions name points in."""
        result = await cdp_call(cdp, "Page.getLayoutMetrics", {})
        metrics = cast(dict[str, object], result) if isinstance(result, dict) else {}
        viewport = metrics.get("cssLayoutViewport")
        if not isinstance(viewport, dict):
            raise InputUnavailable
        fields = cast(dict[str, object], viewport)
        width, height = fields.get("clientWidth"), fields.get("clientHeight")
        if (
            not isinstance(width, int | float)
            or not isinstance(height, int | float)
            or width < 1
            or height < 1
        ):
            raise InputUnavailable
        return float(width), float(height)
