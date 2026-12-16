"""Browser live view: watcher requests, mailboxes and frame pacing.

These helpers carry no CDP state: the hub in ``browser`` owns
the screencast and hands frames to the subscriptions defined here.
"""

import asyncio
import contextlib
from dataclasses import dataclass

JPEG_QUALITY = 70
# Bound the live preview, not the browser viewport or browser_check's cropped image.
# At 1280x800, 42 fps exceeds the bandwidth target even at lower JPEG quality.
MAX_PREVIEW_WIDTH = 1024
MAX_PREVIEW_HEIGHT = 640
MAX_FPS = 42
# Payload budget with room for WebSocket overhead. One busy frame delays the next.
TARGET_BYTES_PER_SECOND = 245_000
BROWSER_UNAVAILABLE = "browser unavailable"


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
    somewhere; that is the only URL that counts as blank. A navigation
    event with no usable URL is not passed here: the hub keeps the last
    known state instead of guessing, so it never flips idle on or off.
    """
    return url in ("", "about:blank")


@dataclass(frozen=True, slots=True)
class LiveRequest:
    """One watcher's request: the run it named and the size it asked for.

    ``run_id`` is ``None`` for a watcher that named no run, which is a
    request for the newest run with a page. The hub keeps one request
    per watcher and derives the shared capture's target and size from
    the requests that remain, so a watcher leaving gives the capture
    back to what the remaining watchers asked for.
    """

    run_id: str | None
    width: int
    height: int


class LiveSubscription:
    """One watcher's newest-frame mailbox."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[bytes | BrowserIdle | None] = asyncio.Queue(maxsize=1)
        # The newest frame that arrived behind a queued idle state. It
        # follows the idle state instead of being dropped for it: after
        # idle ends, that frame may be the last one a still page sends
        # (task 780), and dropping it left the watcher with no picture.
        self._pending_frame: bytes | None = None
        self._closed = False
        self._error: str | None = None

    def offer(self, frame: bytes) -> None:
        """Keep ``frame``, dropping any older frame not yet sent.

        A queued idle state is never dropped for a frame: the state
        change is what the watcher is waiting on. The frame waits
        behind it, replacing any older waiter, and is delivered next.
        """
        if self._closed:
            return
        if not self._queue.full():
            self._pending_frame = None
            self._queue.put_nowait(frame)
            return
        queued = self._queue.get_nowait()
        if isinstance(queued, BrowserIdle):
            self._queue.put_nowait(queued)
            self._pending_frame = frame
            return
        self._queue.put_nowait(frame)

    def offer_idle(self, idle: bool) -> None:
        """Keep the newest idle state, dropping any older queued item.

        Going idle also drops a frame waiting behind the previous idle
        state: it is the stale prior picture, not the blank page's. Idle
        ending keeps that waiter, which arrived after the idle state it
        waits behind and is the new page's frame.
        """
        if self._closed:
            return
        if idle:
            self._pending_frame = None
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
        self._pending_frame = None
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
        if self._pending_frame is not None and self._queue.empty():
            self._queue.put_nowait(self._pending_frame)
            self._pending_frame = None
        return item


def jpeg_size(payload: bytes) -> tuple[int, int] | None:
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


def as_number(value: object) -> float | None:
    """A frame metadata number, or ``None`` for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
