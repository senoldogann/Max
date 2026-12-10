"""One desktop capture for authenticated viewers, with bounded H.264 queues."""

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from contextlib import suppress

from maxd.live.browser import LiveSubscriptionClosed
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError, StartDesktop, start_desktop
from maxd.live.desktop_frames import DesktopPicture, desktop_frame
from maxd.live.frames import encode_frame

_LOG = logging.getLogger(__name__)
_QUEUE_DEPTH = 5


class DesktopSubscription:
    """Preserve decode order; after a drop only a key frame may restart it."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[bytes | DesktopLiveError | None] = asyncio.Queue(_QUEUE_DEPTH)
        self._needs_key = True
        self._closed = False

    def reset(self) -> None:
        self._needs_key = True
        while not self._queue.empty():
            _ = self._queue.get_nowait()

    def offer(self, frame: bytes, key: bool) -> bool:
        """Return whether the viewer now needs the encoder to make a key."""
        if self._closed:
            return False
        if self._queue.full():
            self.reset()
            if not key:
                return True
        if self._needs_key and not key:
            return False
        self._queue.put_nowait(frame)
        self._needs_key = False
        return False

    def close(self, error: DesktopLiveError | None) -> None:
        if not self._closed:
            self._closed = True
            self.reset()
            self._queue.put_nowait(error)

    async def get(self) -> bytes:
        result = await self._queue.get()
        if result is None:
            raise LiveSubscriptionClosed(None)
        if isinstance(result, DesktopLiveError):
            raise result
        return result


class DesktopLiveHub:
    """Start capture on the first viewer; close it when the last one goes."""

    def __init__(self, start: StartDesktop) -> None:
        self._start = start
        self._lock = asyncio.Lock()
        self._capture: DesktopCapture | None = None
        self._generation: object | None = None
        self._watchers: set[DesktopSubscription] = set()
        self._retire: asyncio.Task[None] | None = None
        self._closed = False
        self._sequence = 0
        self.encode_samples_ms: deque[float] = deque(maxlen=4096)

    async def subscribe(self, width: int, height: int) -> DesktopSubscription:
        viewer = DesktopSubscription()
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
            await self._stop()
            raise DesktopLiveError("desktop_unavailable", "The Mac stopped desktop capture.")

    async def _close_opening(self, opening: asyncio.Task[DesktopCapture]) -> None:
        try:
            capture = await opening
        except Exception:
            return
        await self._close_capture(capture)

    async def _close_capture(self, capture: DesktopCapture) -> None:
        try:
            await asyncio.to_thread(capture.close)
        except Exception as error:
            _LOG.warning("desktop_live_close_failed", extra={"kind": type(error).__name__})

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
    return DesktopLiveHub(start_desktop)
