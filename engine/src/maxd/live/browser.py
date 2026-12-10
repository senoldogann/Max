"""Browser live view adapter: CDP screencast on the shared ChromeSession.

Capture runs only while someone watches: the first subscriber starts
``Page.startScreencast`` and the last one to leave stops it. Every frame is
acknowledged, frames beyond ``MAX_FPS`` are dropped so the stream stays
inside the live-view bitrate budget, and each subscriber keeps only the
newest frame, so a slow socket drops frames instead of queueing them without
bound. While capture runs a watchdog probes the CDP session; if the browser
closed or restarted under it, capture restarts on the current session for the
remaining watchers, or their subscriptions end with an error when Chrome
cannot start again. The screencast never holds the browser actions lock.
"""

import asyncio
import base64
import binascii
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import cast

from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import ChromeSession
from maxd.live.frames import FrameType, LiveFrame, StreamKind, encode_frame

logger = logging.getLogger(__name__)


async def _cdp_send(cdp: CDPSession, method: str, params: dict[str, object]) -> None:
    """Send one CDP command; Playwright types the params dict as unknown."""
    send = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    await send(method, params)


JPEG_QUALITY = 70
MAX_DIMENSION = 4096
# Budget: at least 30 fps at no more than 2 Mbit/s. Chrome emits up to
# 60 fps on an animated page, about 3.5 Mbit/s at quality 70; pacing to a
# little over 30 keeps the floor with margin and halves the bitrate.
MAX_FPS = 32
# How often the watchdog probes the CDP session while capture runs, so a
# browser that closed or restarted under the screencast is noticed even
# though no frame (and therefore no ack) arrives to fail.
PROBE_INTERVAL_SECONDS = 1.0
BROWSER_UNAVAILABLE = "browser unavailable"


class LiveSubscriptionClosed(Exception):
    """A subscription ended; ``error`` is what the watcher should be told."""

    def __init__(self, error: str | None) -> None:
        super().__init__(error or "live view closed")
        self.error = error


class LiveSubscription:
    """One watcher's newest-frame mailbox."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=1)
        self._closed = False
        self._error: str | None = None

    def offer(self, frame: bytes) -> None:
        """Keep ``frame``, dropping any older frame not yet sent."""
        if self._closed:
            return
        if self._queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(frame)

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

    async def get(self) -> bytes:
        """Wait for the newest frame not yet delivered to this watcher."""
        frame = await self._queue.get()
        if frame is None:
            raise LiveSubscriptionClosed(self._error)
        return frame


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

    @property
    def is_capturing(self) -> bool:
        """Whether CDP screencast capture is running."""
        return self._capturing

    @property
    def watcher_count(self) -> int:
        """How many watchers are subscribed."""
        return len(self._watchers)

    async def subscribe(self, max_width: int, max_height: int) -> LiveSubscription:
        """Start watching at up to ``max_width`` x ``max_height`` pixels.

        The first watcher starts capture; a later watcher asking for a
        larger picture restarts capture at the larger size.
        """
        if max_width < 1 or max_height < 1:
            raise ValueError("max_width and max_height must be at least 1")
        width = min(max_width, MAX_DIMENSION)
        height = min(max_height, MAX_DIMENSION)
        subscription = LiveSubscription()
        async with self._lock:
            if self._closed:
                raise RuntimeError("live hub is closed")
            self._watchers.add(subscription)
            try:
                if not self._capturing:
                    await self._start_capture(width, height)
                elif not await self._capture_is_live():
                    # The browser closed or restarted under the old CDP
                    # session: capture again on the current session, at the
                    # largest size anyone watching asked for.
                    wanted = (max(width, self._max_width), max(height, self._max_height))
                    await self._stop_capture()
                    await self._start_capture(*wanted)
                elif width > self._max_width or height > self._max_height:
                    await self._restart_capture(
                        max(width, self._max_width), max(height, self._max_height)
                    )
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
            if not self._watchers and self._capturing:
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

    async def _start_capture(self, width: int, height: int) -> None:
        session = self._session
        if not isinstance(session, ChromeSession):
            session = await session()
        await session.start()
        cdp = await session.new_cdp_session()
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
        self._max_width = 0
        self._max_height = 0
        watchdog = self._watchdog
        if watchdog is not None and watchdog is not asyncio.current_task():
            self._watchdog = None
            watchdog.cancel()
        if cdp is None:
            return
        try:
            await _cdp_send(cdp, "Page.stopScreencast", {})
        except PlaywrightError as error:
            logger.warning("live_browser_stop_failed", extra={"error": str(error)})
        try:
            await cdp.detach()
        except PlaywrightError as error:
            logger.warning("live_browser_detach_failed", extra={"error": str(error)})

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
        """Probe capture while it runs; recover a stale session in place."""
        while True:
            await asyncio.sleep(PROBE_INTERVAL_SECONDS)
            async with self._lock:
                if not self._capturing or not self._watchers:
                    return
                if await self._capture_is_live():
                    continue
                wanted = (self._max_width, self._max_height)
                await self._stop_capture()
                try:
                    await self._start_capture(*wanted)
                except Exception:
                    logger.exception("live_browser_restart_failed")
                    self._end_watchers(BROWSER_UNAVAILABLE)
                    await self._stop_capture()
                    return

    def _on_screencast_frame(self, params: dict[str, object]) -> None:
        cdp = self._cdp
        session_id = params.get("sessionId")
        if cdp is not None and isinstance(session_id, int):
            task = asyncio.create_task(self._ack(cdp, session_id))
            self._ack_tasks.add(task)
            task.add_done_callback(self._ack_tasks.discard)
        if not self._capturing:
            return
        next_due = next_send_time(self._next_due, time.monotonic(), 1 / MAX_FPS)
        if next_due is None:
            return
        self._next_due = next_due
        frame = self._frame_from_event(params)
        if frame is None:
            return
        encoded = encode_frame(frame)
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
