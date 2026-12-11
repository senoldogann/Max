"""Browser live view adapter: CDP screencast on one run's page (task 138).

The screencast follows the run the watcher looks at, or the newest run with
a page when the watcher names none. The first watcher starts capture; the
last one stops it. All frames are acknowledged, but rate-limited delivery
and newest-only mailboxes prevent a slow socket from backing up capture. A
watchdog follows a page that appears, restarts capture after a browser
restart and shows the idle state while no run has a page. The screencast
never holds the browser actions lock.
"""

import asyncio
import base64
import binascii
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast

from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import BrowserDriverError, ChromeSession
from maxd.live.frames import FrameType, LiveFrame, StreamKind, encode_frame

logger = logging.getLogger(__name__)


async def _cdp_send(cdp: CDPSession, method: str, params: dict[str, object]) -> None:
    """Send one CDP command; Playwright types the params dict as unknown."""
    send = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    await send(method, params)


def _page_already_closed(error: PlaywrightError) -> bool:
    """Whether the error just means the page/context/browser is already gone.

    A run's tab closing under the screencast (task 138) makes the stop and
    detach calls fail this way; that is expected, not a warning.
    """
    text = str(error).lower()
    return "has been closed" in text or "session closed" in text or "target closed" in text


async def _stop_step(event: str, work: Awaitable[None]) -> None:
    """Run one capture-teardown step, bounded and quiet about closed pages."""
    try:
        async with asyncio.timeout(STOP_TIMEOUT_SECONDS):
            await work
    except TimeoutError:
        logger.warning(event, extra={"error": "timed out"})
    except PlaywrightError as error:
        level = logging.DEBUG if _page_already_closed(error) else logging.WARNING
        logger.log(level, event, extra={"error": str(error)})


async def _cdp_call(cdp: CDPSession, method: str, params: dict[str, object]) -> object:
    """Send one CDP command and return its result."""
    call = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    return await call(method, params)


async def _current_page_url(cdp: CDPSession) -> str | None:
    """The URL of the page the screencast shows, or ``None`` when unreadable."""
    try:
        result = await _cdp_call(cdp, "Page.getNavigationHistory", {})
    except PlaywrightError as error:
        logger.warning("live_browser_url_probe_failed", extra={"error": str(error)})
        return None
    if not isinstance(result, dict):
        return None
    history = cast(dict[str, object], result)
    raw_entries = history.get("entries")
    index = history.get("currentIndex")
    if not isinstance(raw_entries, list) or not isinstance(index, int):
        return None
    entries = cast(list[object], raw_entries)
    if not 0 <= index < len(entries):
        return None
    raw_entry = entries[index]
    entry = cast(dict[str, object], raw_entry) if isinstance(raw_entry, dict) else None
    if entry is None:
        return None
    url = entry.get("url")
    return url if isinstance(url, str) else None


JPEG_QUALITY = 70
# Bound the live preview, not the browser viewport or browser_check's cropped image.
# At 1280x800, 42 fps exceeds the bandwidth target even at lower JPEG quality.
MAX_PREVIEW_WIDTH = 1024
MAX_PREVIEW_HEIGHT = 640
MAX_FPS = 42
# Payload budget with room for WebSocket overhead. One busy frame delays the next.
TARGET_BYTES_PER_SECOND = 245_000
# How often the watchdog probes the CDP session while capture runs, so a
# browser that closed or restarted under the screencast is noticed even
# though no frame (and therefore no ack) arrives to fail.
PROBE_INTERVAL_SECONDS = 1.0
# Each teardown step gets this long before capture stop gives up on it, so
# a page that no longer answers cannot stall unsubscribe or shutdown.
STOP_TIMEOUT_SECONDS = 0.5
BROWSER_UNAVAILABLE = "browser unavailable"


class _NoPage(Exception):
    """The watched run has no page to screencast; the watchers show idle."""


class LiveSubscriptionClosed(Exception):
    """A subscription ended; ``error`` is what the watcher should be told."""

    def __init__(self, error: str | None) -> None:
        super().__init__(error or "live view closed")
        self.error = error


@dataclass(frozen=True, slots=True)
class BrowserIdle:
    """The browser has no page, or only a blank one: nothing to show.

    Sent when the page goes blank and when it stops being blank, so a
    watcher can tell idle from a stalled stream without a timer.
    """

    idle: bool


def is_blank_page(url: str) -> bool:
    """Whether ``url`` is a blank page.

    A fresh shared browser sits on ``about:blank`` until a run navigates
    somewhere; that is the only URL that counts as blank. An unreadable
    URL is not passed here: the hub keeps the last known state instead
    of guessing, so a failed probe never flips idle on or off.
    """
    return url in ("", "about:blank")


class LiveSubscription:
    """One watcher's newest-frame mailbox."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[bytes | BrowserIdle | None] = asyncio.Queue(maxsize=1)
        self._closed = False
        self._error: str | None = None

    def offer(self, frame: bytes) -> None:
        """Keep ``frame``, dropping any older frame not yet sent.

        A queued idle state is never dropped for a frame: the state
        change is what the watcher is waiting on, and frames keep coming.
        """
        if self._closed:
            return
        if self._queue.full():
            queued = self._queue.get_nowait()
            if isinstance(queued, BrowserIdle):
                self._queue.put_nowait(queued)
                return
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(frame)

    def offer_idle(self, idle: bool) -> None:
        """Keep the newest idle state, dropping any older queued item."""
        if self._closed:
            return
        if self._queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(BrowserIdle(idle))

    def close(self, error: str | None) -> None:
        """End the subscription; a waiting ``get`` raises with ``error``."""
        if self._closed:
            return
        self._closed = True
        self._error = error
        if self._queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(None)

    async def get(self) -> bytes | BrowserIdle:
        """Wait for the newest frame or idle state not yet delivered."""
        item = await self._queue.get()
        if item is None:
            raise LiveSubscriptionClosed(self._error)
        return item


def _jpeg_size(payload: bytes) -> tuple[int, int] | None:
    """Width and height from the JPEG start-of-frame segment, if present."""
    if len(payload) < 4 or payload[0] != 0xFF or payload[1] != 0xD8:
        return None
    offset = 2
    while offset + 4 <= len(payload):
        if payload[offset] != 0xFF:
            return None
        marker = payload[offset + 1]
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD9:
            offset += 2
            continue
        length = int.from_bytes(payload[offset + 2 : offset + 4], "big")
        if length < 2 or offset + 2 + length > len(payload):
            return None
        if marker in (0xC0, 0xC1, 0xC2) and length >= 7:
            height = int.from_bytes(payload[offset + 5 : offset + 7], "big")
            width = int.from_bytes(payload[offset + 7 : offset + 9], "big")
            if width > 0 and height > 0:
                return width, height
            return None
        offset += 2 + length
    return None


def frame_interval(frame_bytes: int) -> float:
    return max(1 / MAX_FPS, frame_bytes / TARGET_BYTES_PER_SECOND)


def next_send_time(next_due: float, now: float, interval: float) -> float | None:
    """When the frame after this one may go out, or ``None`` to drop this one.

    The due time advances one ``interval`` per sent frame, so a 60 fps source
    with jitter still yields a steady ``1 / interval`` rate instead of
    dropping to 20 fps; after a pause longer than one interval the schedule
    restarts from ``now`` rather than bursting to catch up.
    """
    if now < next_due:
        return None
    if now - next_due >= interval:
        return now + interval
    return next_due + interval


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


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
        # Whether the page the screencast shows is blank; None until the
        # first URL probe answers. Frames are held while blank, and the
        # watchers hear about every change.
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
        self, max_width: int, max_height: int, run_id: str | None = None
    ) -> LiveSubscription:
        """Start watching at up to ``max_width`` x ``max_height`` pixels.

        ``run_id`` picks the run's page; without it the newest run with a
        page is followed. A watcher that names another run moves capture to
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

    async def _sync_capture(self, subscription: LiveSubscription | None = None) -> None:
        """Match capture to the wanted size and the watched run.

        Capture keeps running while the watched run has a page; a stale CDP
        session is replaced in place; no page shows the idle state and is
        probed again on the next tick, so a page that appears later is
        followed without a new watcher.
        """
        width, height = self._wanted
        if self._capturing and await self._capture_is_live():
            if width > self._max_width or height > self._max_height:
                await self._restart_capture(
                    max(width, self._max_width), max(height, self._max_height)
                )
            await self._refresh_blank()
            return
        if self._capturing:
            await self._stop_capture()
        try:
            await self._start_capture(width, height)
        except _NoPage:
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

    def _announce_idle(self, idle: bool) -> None:
        for watcher in list(self._watchers):
            watcher.offer_idle(idle)

    async def _start_capture(self, width: int, height: int) -> None:
        session = self._session
        if not isinstance(session, ChromeSession):
            session = await session()
        try:
            cdp = await session.new_cdp_session(self._watched_run)
        except BrowserDriverError as error:
            raise _NoPage from error
        self._cdp = cdp
        cdp.on("Page.screencastFrame", self._on_screencast_frame)
        try:
            await self._send_start(cdp, width, height)
        except BaseException:
            self._cdp = None
            with contextlib.suppress(PlaywrightError):
                await cdp.detach()
            raise
        self._capturing = True
        self._max_width = width
        self._max_height = height
        await self._refresh_blank()
        self._ensure_watchdog()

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
            await _cdp_send(cdp, "Page.stopScreencast", {})
            await self._send_start(cdp, width, height)
        except BaseException:
            await self._stop_capture()
            raise
        self._max_width = width
        self._max_height = height

    async def _send_start(self, cdp: CDPSession, width: int, height: int) -> None:
        await _cdp_send(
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
        await _stop_step("live_browser_stop_failed", _cdp_send(cdp, "Page.stopScreencast", {}))
        await _stop_step("live_browser_detach_failed", cdp.detach())

    async def _capture_is_live(self) -> bool:
        """Whether the CDP session capture runs on still answers."""
        cdp = self._cdp
        if cdp is None:
            return False
        try:
            await _cdp_send(cdp, "Page.getLayoutMetrics", {})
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
                    await self._sync_capture()
                except Exception:
                    logger.exception("live_browser_restart_failed")
                    self._end_watchers(BROWSER_UNAVAILABLE)
                    await self._stop_capture()
                    return

    async def _refresh_blank(self) -> None:
        """Re-read the page URL and tell the watchers when blankness changes.

        An unreadable URL keeps the last known state: a failed probe must
        never flip idle on or off by itself. A watcher only hears about a
        change into or out of idle; joining a blank browser is told at
        subscribe time instead.
        """
        cdp = self._cdp
        if cdp is None:
            return
        url = await _current_page_url(cdp)
        if url is None:
            return
        blank = is_blank_page(url)
        if blank == self._blank:
            return
        was_blank = self._blank
        self._blank = blank
        if blank or was_blank:
            for watcher in list(self._watchers):
                watcher.offer_idle(blank)

    def _on_screencast_frame(self, params: dict[str, object]) -> None:
        cdp = self._cdp
        session_id = params.get("sessionId")
        if cdp is not None and isinstance(session_id, int):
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
            await _cdp_send(cdp, "Page.screencastFrameAck", {"sessionId": session_id})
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
        size = _jpeg_size(payload)
        if size is None:
            device_width = _number(fields.get("deviceWidth"))
            device_height = _number(fields.get("deviceHeight"))
            if device_width is None or device_height is None:
                return None
            size = (max(int(device_width), 1), max(int(device_height), 1))
        timestamp = _number(fields.get("timestamp"))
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
