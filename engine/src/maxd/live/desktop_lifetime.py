"""Small thread-safe lifetime contracts for the native desktop adapter."""

from collections.abc import Callable
from threading import Lock


class SampleHealth:
    """A complete image or explicit ScreenCaptureKit idle sample proves life."""

    def __init__(self, timeout: float) -> None:
        self._fresh: float | None = None
        self._timeout = timeout

    def observe(self, now: float) -> None:
        # Caller holds the same lock as the current image buffer.
        self._fresh = now

    def stale(self, now: float) -> bool:
        return self._fresh is not None and now - self._fresh >= self._timeout


class EncodeSlot:
    """Release a slot once whether submit reports an error, calls back, or both."""

    def __init__(self, release: Callable[[], None]) -> None:
        self._lock = Lock()
        self._release: Callable[[], None] | None = release

    def finish(self) -> bool:
        with self._lock:
            release, self._release = self._release, None
        if release is None:
            return False
        release()
        return True
