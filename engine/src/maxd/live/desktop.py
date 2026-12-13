"""One desktop capture for authenticated viewers, with bounded H.264 queues."""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

from maxd.live.browser import LiveSubscriptionClosed
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError, StartDesktop, start_desktop
from maxd.live.desktop_frames import DesktopPicture, desktop_frame
from maxd.live.desktop_window import DESKTOP_STALL_SECONDS, DesktopWindow
from maxd.live.frames import encode_frame

_LOG = logging.getLogger(__name__)
_QUEUE_DEPTH = 5


@dataclass(frozen=True, slots=True)
class DesktopPacket:
    wire: bytes
    published_at: float


class DesktopSubscription:
    """Preserve decode order; after a drop only a key frame may restart it."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._queue: asyncio.Queue[DesktopPacket | DesktopLiveError | None] = asyncio.Queue(
            _QUEUE_DEPTH
        )
        self._needs_key = True
        self._closed = False
        self._window = DesktopWindow()
        self._gap = False
        self._clock = clock

    def reset(self) -> None:
        self._needs_key = True
        while not self._queue.empty():
            _ = self._queue.get_nowait()

    def resync(self) -> bool:
        """The client dropped what it had in flight and asked for a key
        frame: stop waiting for those ACKs and for the gap they left.
        Returns whether the caller asks the hub for a key now. A resync
        inside the floor is remembered and applied once the floor
        passes, and no key is requested for it yet: forcing one now
        would only drop it on the still-blocked window, and a client
        asking after every frame would force a key from the shared
        encoder every time. The call that applies the remembered
        resync asks for its key."""
        if self._window.resync(self._clock()):
            self._gap = False
            return True
        return False

    def offer(self, frame: bytes, key: bool) -> bool:
        """Return whether the viewer now needs the encoder to make a key."""
        if self._closed:
            return False
        now = self._clock()
        if self._window.apply_due_resync(now):
            # The remembered resync applies here: queued frames are
            # pre-resync, and this call asks for the key unless this
            # frame already is that key.
            self._gap = False
            self.reset()
            if not key:
                return True
        elif self._window.blocked(now) or self._gap:
            self._drop()
            return False
        if self._queue.full():
            self.reset()
            if not key:
                return True
        if self._needs_key and not key:
            return False
        self._queue.put_nowait(DesktopPacket(frame, now))
        self._needs_key = False
        return False

    def close(self, error: DesktopLiveError | None) -> None:
        if not self._closed:
            self._closed = True
            self.reset()
            self._queue.put_nowait(error)

    def _drop(self) -> None:
        if not self._closed:
            self._gap = True
            self.reset()

    def prepare_send(self, packet: DesktopPacket) -> bool:
        if self._closed:
            return False
        now = self._clock()
        if self._window.apply_due_resync(now):
            # This packet and the queue behind it are pre-resync
            # deltas the client dropped. Dropping them leaves a gap,
            # so the sender asks for the key through needs_fresh_key
            # instead of sending deltas into the cleared window.
            self._drop()
            return False
        if self._window.blocked(now) or now - packet.published_at >= DESKTOP_STALL_SECONDS:
            self._drop()
            return False
        sequence = int.from_bytes(packet.wire[4:12], "big")
        self._window.sent(sequence, now)
        if self._window.full and not self._queue.empty():
            self._drop()
        return True

    def needs_fresh_key(self) -> bool:
        if self._closed:
            return False
        now = self._clock()
        if self._window.apply_due_resync(now):
            self._gap = False
            self.reset()
            return True
        if self._gap and not self._window.blocked(now):
            self._gap = False
            return True
        return False

    def acknowledge(self, value: object) -> tuple[bool, bool]:
        now = self._clock()
        applied = self._window.apply_due_resync(now)
        valid, resumed = self._window.acknowledge(value, now)
        if applied:
            # The remembered resync applies here, so this ACK asks
            # for the key. The caller's key request resets the queue
            # of a viewer that is still watched; nothing is emptied
            # here, so a closed viewer keeps the end it queued for
            # its sender.
            self._gap = False
            return valid, valid and not self._closed
        # A stall can be detected by the ACK before another frame arrived.
        if resumed:
            self._drop()
        return valid, valid and self.needs_fresh_key()

    async def get_packet(self) -> DesktopPacket:
        result = await self._queue.get()
        if result is None:
            raise LiveSubscriptionClosed(None)
        if isinstance(result, DesktopLiveError):
            raise result
        return result

    async def get(self) -> bytes:
        return (await self.get_packet()).wire


class DesktopLiveHub:
    """Start capture on the first viewer; close it when the last one goes."""

    def __init__(self, start: StartDesktop, clock: Callable[[], float]) -> None:
        self._start = start
        self._clock = clock
        self._lock = asyncio.Lock()
        self._capture: DesktopCapture | None = None
        self._generation: object | None = None
        self._watchers: set[DesktopSubscription] = set()
        self._retire: asyncio.Task[None] | None = None
        self._startup_failure: DesktopLiveError | None = None
        self._closed = False
        self._sequence = 0
        self.encode_samples_ms: deque[float] = deque(maxlen=4096)

    async def subscribe(self, width: int, height: int) -> DesktopSubscription:
        viewer = DesktopSubscription(self._clock)
        async with self._lock:
            if self._closed:
                raise DesktopLiveError("desktop_unavailable", "Desktop live view has closed.")
            if self._retire is not None:
                await asyncio.shield(self._retire)
                self._retire = None
            self._watchers.add(viewer)
            try:
                if self._capture is None:
                    await self._open((width, height))
                self.request_key(viewer)
            except BaseException:
                self._watchers.discard(viewer)
                raise
            return viewer

    async def _open(self, maximum: tuple[int, int]) -> None:
        identity = object()
        self._generation = identity
        self._startup_failure = None
        loop = asyncio.get_running_loop()
        opening = asyncio.create_task(
            asyncio.to_thread(
                self._start,
                maximum,
                lambda frame: _post(loop, self._publish, identity, frame),
                lambda error: _post(loop, self._fail, identity, error),
            )
        )
        try:
            self._capture = await asyncio.shield(opening)
        except asyncio.CancelledError:
            self._generation = None
            self._retire = asyncio.create_task(self._close_opening(opening))
            raise
        except BaseException:
            self._generation = None
            raise
        if self._generation is not identity:
            error, self._startup_failure = self._startup_failure, None
            await self._stop()
            if error is not None:
                raise error
            raise DesktopLiveError("desktop_unavailable", "The Mac stopped desktop capture.")
        _LOG.info("desktop_capture_started", extra={"viewer_count": len(self._watchers)})

    async def _close_opening(self, opening: asyncio.Task[DesktopCapture]) -> None:
        try:
            capture = await opening
        except Exception:
            _LOG.exception("desktop_live_abandoned_open_failed")
            return
        await self._close_capture(capture)

    async def _close_capture(self, capture: DesktopCapture) -> None:
        started = time.monotonic()
        viewer_count = len(self._watchers)
        _LOG.info("desktop_capture_stop_requested", extra={"viewer_count": viewer_count})
        try:
            await asyncio.to_thread(capture.close)
        except Exception as error:
            _LOG.warning(
                "desktop_capture_stop_timeout"
                if isinstance(error, TimeoutError)
                else "desktop_capture_stop_failed",
                exc_info=True,
                extra={
                    "viewer_count": viewer_count,
                    "duration_ms": round((time.monotonic() - started) * 1000, 3),
                    "kind": type(error).__name__,
                },
            )
        else:
            _LOG.info(
                "desktop_capture_stopped",
                extra={
                    "viewer_count": viewer_count,
                    "duration_ms": round((time.monotonic() - started) * 1000, 3),
                },
            )

    async def _stop(self) -> None:
        capture, self._capture = self._capture, None
        self._generation = None
        if capture is not None:
            self._retire = asyncio.create_task(self._close_capture(capture))
        if self._retire is not None:
            await asyncio.shield(self._retire)
            self._retire = None

    async def unsubscribe(self, viewer: DesktopSubscription) -> None:
        async with self._lock:
            self._watchers.discard(viewer)
            viewer.close(None)
            if not self._watchers:
                await self._stop()

    async def close(self) -> None:
        async with self._lock:
            self._closed = True
            for viewer in self._watchers:
                viewer.close(None)
            self._watchers.clear()
            await self._stop()

    def request_key(self, viewer: DesktopSubscription) -> None:
        if viewer in self._watchers and self._capture is not None:
            viewer.reset()
            self._capture.request_key()

    def _publish(self, identity: object, picture: DesktopPicture) -> None:
        if identity is not self._generation:
            return
        self._sequence += 1
        self.encode_samples_ms.append(picture.encode_ms)
        try:
            frame = encode_frame(desktop_frame(picture, self._sequence))
        except ValueError:
            self._fail(identity, DesktopLiveError("desktop_unavailable", "Invalid desktop frame."))
            return
        needs_key = False
        for viewer in self._watchers:
            needs_key = viewer.offer(frame, picture.key) or needs_key
        if needs_key and self._capture is not None:
            self._capture.request_key()

    def _fail(self, identity: object, error: DesktopLiveError) -> None:
        if identity is not self._generation:
            return
        self._generation = None
        if self._capture is None:
            self._startup_failure = error
        for viewer in self._watchers:
            viewer.close(error)
        self._watchers.clear()
        if self._capture is not None:
            capture, self._capture = self._capture, None
            self._retire = asyncio.create_task(self._close_capture(capture))


def _post[T](
    loop: asyncio.AbstractEventLoop,
    callback: Callable[[object, T], None],
    identity: object,
    value: T,
) -> None:
    with suppress(RuntimeError):
        loop.call_soon_threadsafe(callback, identity, value)


def desktop_hub() -> DesktopLiveHub:
    return DesktopLiveHub(start_desktop, time.monotonic)
