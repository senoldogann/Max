"""Browser live view adapter: CDP screencast on one run's page (task 138).

The screencast follows the newest watcher's request: the run it named, or
the newest run with a page when it named none, at the largest size any
watcher asked for. A watcher that leaves gives the capture back to what
the remaining watchers asked for. The first watcher starts
capture; the last one stops it. All frames are acknowledged, but rate-limited delivery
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
from collections.abc import Awaitable, Callable, Iterable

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
    LiveRequest,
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


def _target_run(requests: Iterable[LiveRequest]) -> str | None:
    """The run capture follows: the newest watcher's, or ``None`` for
    the newest run with a page when that watcher named none (or when
    nobody watches). One capture is shared, so the newest request
    wins; the older watchers get it back when the newest leaves."""
    target: str | None = None
    for request in requests:
        target = request.run_id
    return target


def _capture_size(requests: Iterable[LiveRequest]) -> tuple[int, int]:
    """The size capture runs at: the largest width and height any
    current watcher asked for, so every watcher is served and a large
    watcher leaving shrinks the capture back."""
    width = height = 0
    for request in requests:
        width = max(width, request.width)
        height = max(height, request.height)
    return width, height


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
        # One request per watcher, in subscribe order. The capture's
        # target run and size are derived from these (``_target_run``
        # and ``_capture_size``), never stored beside them, so they
        # cannot disagree with who is still watching.
        self._watchers: dict[LiveSubscription, LiveRequest] = {}
        self._closed = False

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
        with a page. The newest watcher's request is the capture's
        target, so joining moves capture to that run's page, and the
        capture runs at the largest size any watcher asked for. The
        first watcher starts capture, and no page means the idle state.
        """
        if max_width < 1 or max_height < 1:
            raise ValueError("max_width and max_height must be at least 1")
        request = LiveRequest(
            run_id=run_id,
            width=min(max_width, MAX_PREVIEW_WIDTH),
            height=min(max_height, MAX_PREVIEW_HEIGHT),
        )
        subscription = LiveSubscription()
        async with self._lock:
            if self._closed:
                raise RuntimeError("live hub is closed")
            self._watchers[subscription] = request
            try:
                # Inside the try, so a subscribe cancelled while the old
                # capture stops ends only this watcher: removing its
                # request below gives the target back to the others.
                await self._sync_capture(subscription)
                # Watch even while no run has a page: the page that appears
                # later is followed without a new watcher.
                self._ensure_watchdog()
                if not self._no_page and self._blank:
                    # Joining a blank page: say so at once, instead of
                    # leaving the watcher on a white frame with no state.
                    subscription.offer_idle(True)
            except BaseException as error:
                self._watchers.pop(subscription, None)
                if self._watchers and isinstance(error, (asyncio.CancelledError, PlaywrightError)):
                    # Only this subscriber failed: the browser and the
                    # other watchers' requests are fine, so they keep
                    # their stream and the watchdog restarts capture
                    # on the target their requests derive.
                    self._ensure_watchdog()
                    raise
                if not self._capturing:
                    # Capture is down and could not restart: the remaining
                    # watchers get an error instead of a frozen stream.
                    self._end_watchers(BROWSER_UNAVAILABLE)
                    await self._stop_capture()
                raise
        return subscription

    async def unsubscribe(self, subscription: LiveSubscription) -> None:
        """Stop watching; capture stops when the last watcher leaves,
        and otherwise returns to what the remaining watchers asked
        for: their newest target run and their largest size."""
        async with self._lock:
            if self._watchers.pop(subscription, None) is None and self._watchers:
                return
            if not self._watchers:
                if self._capturing:
                    await self._stop_capture()
                return
            try:
                await self._sync_capture(None)
            except asyncio.CancelledError:
                # The leaving watcher is gone either way; the watchdog
                # finishes giving capture back to the remaining ones.
                self._ensure_watchdog()
                raise
            except Exception:
                # The remaining watchers' stream is the watchdog's to
                # recover, not the leaving watcher's error to carry:
                # it retries the sync, and ends them with an error if
                # capture stays down.
                logger.exception("live_browser_restore_failed")
            self._ensure_watchdog()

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
        watchers, self._watchers = self._watchers, {}
        for watcher in watchers:
            watcher.close(error)

    async def _sync_capture(self, subscription: LiveSubscription | None) -> None:
        """Match capture to the current watchers' requests.

        The target run and size are derived from the requests on every
        sync (subscribe, unsubscribe, watchdog tick), never on the
        frame path. Capture keeps running while the target run has a
        page; a stale CDP session is replaced in place; no page shows
        the idle state and the watchdog retries on the next tick, so a
        page that appears later is followed without a new watcher.
        """
        requests = self._watchers.values()
        run_id = _target_run(requests)
        width, height = _capture_size(requests)
        was_blank = self._blank
        if (
            self._capturing
            and run_id == self._captured_run
            and await self._capture_is_live()
            and not self._capture_page_changed(run_id)
        ):
            if (width, height) != (self._max_width, self._max_height):
                await self._restart_capture(width, height, run_id)
            return
        if self._capturing:
            # A stale session, a new target run, or the target run's
            # current tab is no longer the captured one (it adopted a
            # popup, or fell back to the opener): stop the old capture
            # and start on the current page below.
            await self._stop_capture()
        try:
            await self._start_capture(width, height, run_id)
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
        """Follow the target run while someone watches: pages, restarts, idle."""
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
