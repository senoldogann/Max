"""Browser live view adapter: CDP screencast on one run's page (task 138).

The screencast follows the run the watcher looks at, or the newest run with
a page when the watcher names none. The first watcher starts capture; the
last one stops it. All frames are acknowledged, but rate-limited delivery
and newest-only mailboxes prevent a slow socket from backing up capture. A
watchdog follows a page that appears, moves capture to a tab the watched
run adopts (or falls back to), restarts capture after a browser
restart and shows the idle state while no run has a page. The screencast
never holds a run's browser actions lock. Watcher mailboxes and pacing live
in ``browser_stream``, the raw CDP calls in ``browser_cdp``, the capture
lifecycle and its identity logic in ``browser_capture``; the public names
are re-exported here.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import ChromeSession
from maxd.live.browser_capture import BrowserCapture
from maxd.live.browser_cdp import NoPage
from maxd.live.browser_input import BrowserInput, InputUnavailable
from maxd.live.browser_stream import (
    BROWSER_UNAVAILABLE,
    MAX_FPS,
    MAX_PREVIEW_HEIGHT,
    MAX_PREVIEW_WIDTH,
    BrowserIdle,
    LiveSubscription,
    LiveSubscriptionClosed,
    frame_interval,
    is_blank_page,
    next_send_time,
)

__all__ = [
    "BROWSER_UNAVAILABLE",
    "MAX_FPS",
    "BrowserIdle",
    "BrowserLiveHub",
    "InputUnavailable",
    "LiveSubscription",
    "LiveSubscriptionClosed",
    "frame_interval",
    "is_blank_page",
    "next_send_time",
]

logger = logging.getLogger(__name__)

# How often the watchdog probes the CDP session while capture runs, so a
# browser that closed or restarted under the screencast is noticed even
# though no frame (and therefore no ack) arrives to fail.
PROBE_INTERVAL_SECONDS = 1.0


class BrowserLiveHub(BrowserCapture, BrowserInput):
    """Fan the browser screencast out to whoever is watching."""

    def __init__(self, session: ChromeSession | Callable[[], Awaitable[ChromeSession]]) -> None:
        BrowserCapture.__init__(self)
        BrowserInput.__init__(self)
        # A session, or an async provider for the shared one (the browser
        # service owns the profile; screencast must not hold its actions
        # lock, it only needs the session once capture starts).
        self._session = session
        self._lock = asyncio.Lock()
        self._watchers: set[LiveSubscription] = set()
        self._closed = False
        # The run whose page the watcher follows; None follows the newest
        # run with a page, which is what a client that names no run sees.
        self._watched_run: str | None = None
        # The size the newest watcher asked for, kept across restarts.
        self._wanted = (0, 0)

    @property
    def is_capturing(self) -> bool:
        """Whether CDP screencast capture is running."""
        return self._capturing

    @property
    def watcher_count(self) -> int:
        """How many watchers are subscribed."""
        return len(self._watchers)

    async def subscribe(
        self, max_width: int, max_height: int, run_id: str | None
    ) -> LiveSubscription:
        """Start watching at up to ``max_width`` x ``max_height`` pixels.

        ``run_id`` picks the run's page; ``None`` follows the newest run
        with a page. A watcher that names another run moves capture to
        that run's page. The first watcher starts capture, a larger request
        restarts it at the larger size, and no page means the idle state.
        """
        if max_width < 1 or max_height < 1:
            raise ValueError("max_width and max_height must be at least 1")
        width = min(max_width, MAX_PREVIEW_WIDTH)
        height = min(max_height, MAX_PREVIEW_HEIGHT)
        subscription = LiveSubscription()
        async with self._lock:
            if self._closed:
                raise RuntimeError("live hub is closed")
            self._watchers.add(subscription)
            previous_run = self._watched_run
            self._wanted = (max(width, self._wanted[0]), max(height, self._wanted[1]))
            try:
                if run_id is not None and run_id != self._watched_run:
                    # A different run is watched: capture moves to its page.
                    # Inside the try, so a subscribe cancelled while the old
                    # capture stops ends only this watcher: the except branch
                    # below restores the run the others still watch.
                    self._watched_run = run_id
                    if self._capturing:
                        await self._stop_capture()
                await self._sync_capture(subscription)
                # Watch even while no run has a page: the page that appears
                # later is followed without a new watcher.
                self._ensure_watchdog()
                if not self._no_page and self._blank:
                    # Joining a blank page: say so at once, instead of
                    # leaving the watcher on a white frame with no state.
                    subscription.offer_idle(True)
            except BaseException as error:
                self._watchers.discard(subscription)
                if not self._watchers:
                    # Nobody is left to follow the failed run.
                    self._reset_followed_run()
                if self._watchers and isinstance(error, (asyncio.CancelledError, PlaywrightError)):
                    # Only this subscriber failed: the browser and the
                    # other watchers' run are fine, so they keep their
                    # stream and the watchdog restarts capture on it.
                    self._watched_run = previous_run
                    self._ensure_watchdog()
                    raise
                if not self._capturing:
                    # Capture is down and could not restart: the remaining
                    # watchers get an error instead of a frozen stream.
                    self._end_watchers(BROWSER_UNAVAILABLE)
                    self._reset_followed_run()
                    await self._stop_capture()
                raise
        return subscription

    def _reset_followed_run(self) -> None:
        """Forget the followed run and size: the next watcher starts fresh,
        on the newest run, at its own size."""
        self._watched_run = None
        self._wanted = (0, 0)

    async def unsubscribe(self, subscription: LiveSubscription) -> None:
        """Stop watching; capture stops when the last watcher leaves."""
        async with self._lock:
            self._watchers.discard(subscription)
            if self._watchers:
                return
            self._reset_followed_run()
            if self._capturing:
                await self._stop_capture()

    async def close(self) -> None:
        """Stop the screencast, detach CDP and end every subscription.

        Called from the app lifespan before the browser service closes, so
        capture never outlives the session it is attached to. Idempotent;
        subscribing afterwards fails.
        """
        async with self._lock:
            self._closed = True
            self._end_watchers(None)
            await self._stop_capture()
        await self.close_input()

    def _end_watchers(self, error: str | None) -> None:
        watchers, self._watchers = self._watchers, set()
        for watcher in watchers:
            watcher.close(error)

    async def _sync_capture(self, subscription: LiveSubscription | None) -> None:
        """Match capture to the wanted size and the watched run.

        Capture keeps running while the watched run has a page; a stale CDP
        session is replaced in place; no page shows the idle state and the
        watchdog retries on the next tick, so a page that appears later is
        followed without a new watcher.
        """
        width, height = self._wanted
        was_blank = self._blank
        if self._capturing and await self._capture_is_live() and not self._capture_page_changed():
            if width > self._max_width or height > self._max_height:
                await self._restart_capture(
                    max(width, self._max_width), max(height, self._max_height)
                )
            return
        if self._capturing:
            # A stale session, or the watched run's current tab is no
            # longer the captured one (it adopted a popup, or fell back
            # to the opener): stop the old capture and start on the
            # current page below.
            await self._stop_capture()
        try:
            await self._start_capture(width, height)
        except NoPage:
            self._no_page = True
            if subscription is not None:
                subscription.offer_idle(True)
            else:
                self._announce_idle(True)
            return
        if self._no_page:
            self._no_page = False
            if self._blank is not True:
                # A page appeared after an idle gap: frames resume now.
                self._announce_idle(False)
        elif was_blank and self._blank is False:
            # Capture moved off a blank page: the stop reset the blank
            # state, so the restart's seed could not announce this.
            self._announce_idle(False)

    async def _watch_capture(self) -> None:
        """Follow the watched run while someone watches: pages, restarts, idle."""
        while True:
            await asyncio.sleep(PROBE_INTERVAL_SECONDS)
            async with self._lock:
                if self._closed or not self._watchers:
                    return
                try:
                    await self._sync_capture(None)
                except Exception:
                    logger.exception("live_browser_restart_failed")
                    self._end_watchers(BROWSER_UNAVAILABLE)
                    await self._stop_capture()
                    return
