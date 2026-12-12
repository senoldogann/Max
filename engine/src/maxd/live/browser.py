"""Browser live view adapter: CDP screencast on one run's page (task 138).

The screencast follows the run the watcher looks at, or the newest run with
a page when the watcher names none. The first watcher starts capture; the
last one stops it. All frames are acknowledged, but rate-limited delivery
and newest-only mailboxes prevent a slow socket from backing up capture. A
watchdog follows a page that appears, moves capture to a tab the watched
run adopts (or falls back to), restarts capture after a browser
restart and shows the idle state while no run has a page. The screencast
never holds a run's browser actions lock. Watcher mailboxes and pacing live
in ``browser_stream``, the raw CDP calls in ``browser_cdp``; the public names
are re-exported here.
"""

import asyncio
import base64
import binascii
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import cast

from playwright.async_api import CDPSession, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import BrowserDriverError, ChromeSession
from maxd.live.browser_cdp import NoPage, cdp_call, cdp_send, stop_step
from maxd.live.browser_stream import (
    BROWSER_UNAVAILABLE,
    JPEG_QUALITY,
    MAX_FPS,
    MAX_PREVIEW_HEIGHT,
    MAX_PREVIEW_WIDTH,
    BrowserIdle,
    LiveSubscription,
    LiveSubscriptionClosed,
    as_number,
    frame_interval,
    is_blank_page,
    jpeg_size,
    next_send_time,
)
from maxd.live.frames import FrameType, LiveFrame, StreamKind, encode_frame

__all__ = [
    "BROWSER_UNAVAILABLE",
    "MAX_FPS",
    "BrowserIdle",
    "BrowserLiveHub",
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


class BrowserLiveHub:
    """Fan the browser screencast out to whoever is watching."""

    def __init__(self, session: ChromeSession | Callable[[], Awaitable[ChromeSession]]) -> None:
        # A session, or an async provider for the shared one (the browser
        # service owns the profile; screencast must not hold its actions
        # lock, it only needs the session once capture starts).
        self._session = session
        self._lock = asyncio.Lock()
        self._watchers: set[LiveSubscription] = set()
        self._cdp: CDPSession | None = None
        # The session capture last resolved to, and the page its CDP
        # session is attached to. The watchdog compares that page with
        # the watched run's current page: an adopted tab is a different
        # page, so capture moves to it instead of showing the opener.
        self._resolved_session: ChromeSession | None = None
        self._captured_page: Page | None = None
        self._capturing = False
        self._max_width = 0
        self._max_height = 0
        self._sequence = 0
        self._next_due = 0.0
        self._ack_tasks: set[asyncio.Task[None]] = set()
        self._closed = False
        self._watchdog: asyncio.Task[None] | None = None
        # The run whose page the watcher follows; None follows the newest
        # run with a page, which is what a client that names no run sees.
        self._watched_run: str | None = None
        # The size the newest watcher asked for, kept across restarts.
        self._wanted = (0, 0)
        # No run has a page right now: watchers are told once, not per probe.
        self._no_page = False
        # Whether the page the screencast shows is blank; None until
        # capture start seeds it from the frame tree. Frames are held
        # while blank, and the watchers hear about every change.
        self._blank: bool | None = None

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
            if run_id is not None and run_id != self._watched_run:
                # A different run is watched: capture moves to its page.
                self._watched_run = run_id
                if self._capturing:
                    await self._stop_capture()
            self._wanted = (max(width, self._wanted[0]), max(height, self._wanted[1]))
            try:
                await self._sync_capture(subscription)
                # Watch even while no run has a page: the page that appears
                # later is followed without a new watcher.
                self._ensure_watchdog()
                if not self._no_page and self._blank:
                    # Joining a blank page: say so at once, instead of
                    # leaving the watcher on a white frame with no state.
                    subscription.offer_idle(True)
            except BaseException:
                self._watchers.discard(subscription)
                if not self._capturing:
                    # Capture is down and could not restart: the remaining
                    # watchers get an error instead of a frozen stream.
                    self._end_watchers(BROWSER_UNAVAILABLE)
                    await self._stop_capture()
                raise
        return subscription

    async def unsubscribe(self, subscription: LiveSubscription) -> None:
        """Stop watching; capture stops when the last watcher leaves."""
        async with self._lock:
            self._watchers.discard(subscription)
            if self._watchers:
                return
            # The next watcher starts fresh: the newest run, its own size.
            self._watched_run = None
            self._wanted = (0, 0)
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

    def _announce_idle(self, idle: bool) -> None:
        for watcher in list(self._watchers):
            watcher.offer_idle(idle)

    def _capture_page_changed(self) -> bool:
        """Whether the watched run's current page is not the captured one.

        Identity, not URL: an adopted popup is a new page even before it
        navigates, and the opener it replaces still answers CDP probes,
        so liveness alone would keep showing the opener.
        """
        session = self._resolved_session
        if session is None:
            return False
        return session.live_page(self._watched_run) is not self._captured_page

    async def _start_capture(self, width: int, height: int) -> None:
        session = self._session
        if not isinstance(session, ChromeSession):
            session = await session()
        self._resolved_session = session
        # Read the page before attaching: if the run adopts a tab while
        # the CDP session opens, the stored page is the older one and
        # the next watchdog tick moves capture again, never the reverse.
        page = session.live_page(self._watched_run)
        try:
            cdp = await session.new_cdp_session(self._watched_run)
        except BrowserDriverError as error:
            raise NoPage from error
        self._cdp = cdp
        self._captured_page = page

        def on_frame(params: dict[str, object]) -> None:
            self._on_screencast_frame(cdp, params)

        def on_navigated(params: dict[str, object]) -> None:
            self._on_frame_navigated(cdp, params)

        cdp.on("Page.screencastFrame", on_frame)
        cdp.on("Page.frameNavigated", on_navigated)
        try:
            # The Page domain must be enabled for frameNavigated events to
            # arrive; the enable goes first so no navigation is missed.
            await cdp_send(cdp, "Page.enable", {})
            await self._seed_blank_state(cdp)
            await self._send_start(cdp, width, height)
        except BaseException:
            self._cdp = None
            self._captured_page = None
            with contextlib.suppress(PlaywrightError):
                await cdp.detach()
            raise
        self._capturing = True
        self._max_width = width
        self._max_height = height
        self._ensure_watchdog()

    async def _seed_blank_state(self, cdp: CDPSession) -> None:
        """Seed the blank state once from the page capture starts on.

        A fresh shared browser sits on about:blank until a run navigates
        somewhere; without this seed a watcher joining before any
        navigation gets white screencast frames instead of the idle state.
        One Page.getFrameTree call, right after Page.enable and before
        Page.startScreencast; if the call raises it raises like the other
        capture-start CDP calls do. A result with no usable URL keeps the
        last known state, like a navigation event with no URL does.
        """
        result = await cdp_call(cdp, "Page.getFrameTree", {})
        if not isinstance(result, dict):
            return
        tree = cast(dict[str, object], result).get("frameTree")
        if not isinstance(tree, dict):
            return
        frame = cast(dict[str, object], tree).get("frame")
        if not isinstance(frame, dict):
            return
        url = cast(dict[str, object], frame).get("url")
        if isinstance(url, str):
            self._apply_page_url(url)

    def _ensure_watchdog(self) -> None:
        """One watchdog per hub, while anyone watches."""
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = asyncio.create_task(self._watch_capture())

    async def _restart_capture(self, width: int, height: int) -> None:
        cdp = self._cdp
        if cdp is None:
            await self._start_capture(width, height)
            return
        try:
            await cdp_send(cdp, "Page.stopScreencast", {})
            await self._send_start(cdp, width, height)
        except BaseException:
            await self._stop_capture()
            raise
        self._max_width = width
        self._max_height = height

    async def _send_start(self, cdp: CDPSession, width: int, height: int) -> None:
        await cdp_send(
            cdp,
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": JPEG_QUALITY,
                "maxWidth": width,
                "maxHeight": height,
                "everyNthFrame": 1,
            },
        )

    async def _stop_capture(self) -> None:
        cdp, self._cdp = self._cdp, None
        self._captured_page = None
        self._capturing = False
        self._blank = None
        self._no_page = False
        self._max_width = 0
        self._max_height = 0
        watchdog = self._watchdog
        if watchdog is not None and watchdog is not asyncio.current_task():
            self._watchdog = None
            watchdog.cancel()
        if cdp is None:
            return
        await stop_step("live_browser_stop_failed", cdp_send(cdp, "Page.stopScreencast", {}))
        await stop_step("live_browser_detach_failed", cdp.detach())

    async def _capture_is_live(self) -> bool:
        """Whether the CDP session capture runs on still answers."""
        cdp = self._cdp
        if cdp is None:
            return False
        try:
            await cdp_send(cdp, "Page.getLayoutMetrics", {})
        except PlaywrightError as error:
            logger.warning("live_browser_stale_session", extra={"error": str(error)})
            return False
        return True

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

    def _apply_page_url(self, url: str) -> None:
        """Fold one page URL into the blank state and tell the watchers.

        The one path both the capture-start seed and Page.frameNavigated
        use: a change into or out of blank is announced, anything else
        leaves the watchers alone.
        """
        blank = is_blank_page(url)
        if blank == self._blank:
            return
        was_blank = self._blank
        self._blank = blank
        if blank or was_blank:
            self._announce_idle(blank)

    def _on_frame_navigated(self, cdp: CDPSession, params: dict[str, object]) -> None:
        """Follow the page out of (and into) the idle state on navigation.

        The CDP session reports every main-frame navigation, so the
        screencast learns the page left about:blank from the event
        instead of polling its URL. A subframe's navigation is not the
        page the screencast shows and is ignored; a watcher only hears
        about a change into or out of idle, and joining a blank browser
        is told at subscribe time instead.
        """
        if cdp is not self._cdp:
            # The capture this one replaced (an adopted tab moved it):
            # the old page's navigations no longer set the idle state.
            return
        frame = params.get("frame")
        if not isinstance(frame, dict):
            return
        frame = cast(dict[str, object], frame)
        if frame.get("parentId") is not None:
            return
        url = frame.get("url")
        if not isinstance(url, str):
            return
        self._apply_page_url(url)

    def _on_screencast_frame(self, cdp: CDPSession, params: dict[str, object]) -> None:
        if cdp is not self._cdp:
            # A frame from the capture this one replaced (an adopted tab
            # moved it): the old page must not leak into the live view.
            return
        session_id = params.get("sessionId")
        if isinstance(session_id, int):
            task = asyncio.create_task(self._ack(cdp, session_id))
            self._ack_tasks.add(task)
            task.add_done_callback(self._ack_tasks.discard)
        now = time.monotonic()
        if not self._capturing or self._blank or now < self._next_due:
            return
        frame = self._frame_from_event(params)
        if frame is None:
            return
        encoded = encode_frame(frame)
        next_due = next_send_time(self._next_due, now, frame_interval(len(encoded)))
        assert next_due is not None  # The due check above uses this same time.
        self._next_due = next_due
        for watcher in list(self._watchers):
            watcher.offer(encoded)

    async def _ack(self, cdp: CDPSession, session_id: int) -> None:
        try:
            await cdp_send(cdp, "Page.screencastFrameAck", {"sessionId": session_id})
        except PlaywrightError as error:
            # Expected once capture stops and the CDP session detaches.
            logger.warning(
                "live_browser_ack_failed", extra={"session_id": session_id, "error": str(error)}
            )

    def _frame_from_event(self, params: dict[str, object]) -> LiveFrame | None:
        data = params.get("data")
        if not isinstance(data, str):
            return None
        try:
            payload = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            logger.warning("live_browser_bad_frame")
            return None
        metadata = params.get("metadata")
        fields = cast(dict[str, object], metadata) if isinstance(metadata, dict) else {}
        size = jpeg_size(payload)
        if size is None:
            device_width = as_number(fields.get("deviceWidth"))
            device_height = as_number(fields.get("deviceHeight"))
            if device_width is None or device_height is None:
                return None
            size = (max(int(device_width), 1), max(int(device_height), 1))
        timestamp = as_number(fields.get("timestamp"))
        capture_ms = int(timestamp * 1000) if timestamp is not None else int(time.time() * 1000)
        self._sequence += 1
        return LiveFrame(
            stream=StreamKind.BROWSER,
            frame_type=FrameType.JPEG,
            sequence=self._sequence,
            capture_timestamp_ms=max(capture_ms, 0),
            width=size[0],
            height=size[1],
            payload=payload,
        )
