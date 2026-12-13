"""Per-viewer desktop credits (the browser stream does not use this)."""

import logging
from collections import deque

# Five unacknowledged pictures are about 166 ms of backlog at 30 fps.
DESKTOP_WINDOW_FRAMES = 5
DESKTOP_STALL_SECONDS = 0.5
# A resync sooner than this after the previous one is not applied yet:
# the real client asks at most once a second, so a faster repeat only
# switches off the back-pressure the window exists for. It is remembered
# and applied once the floor passes, so the floor delays recovery and
# cannot cancel it.
DESKTOP_RESYNC_FLOOR_SECONDS = 0.5
_MAX_SEQUENCE = 2**64 - 1
_LOG = logging.getLogger(__name__)


class DesktopWindow:
    def __init__(self) -> None:
        self._outstanding: deque[int] = deque()
        self._last_sent: int | None = None
        self._last_ack: int | None = None
        self._progress = 0.0
        self._stalled_since: float | None = None
        self._last_resync: float | None = None
        self._pending_resync = False

    def blocked(self, now: float) -> bool:
        if (
            self._outstanding
            and self._stalled_since is None
            and now - self._progress >= DESKTOP_STALL_SECONDS
        ):
            self._stalled_since = self._progress + DESKTOP_STALL_SECONDS
            _LOG.info(
                "desktop_stalled",
                extra={
                    "outstanding": len(self._outstanding),
                    "stall_seconds": now - self._progress,
                },
            )
        return self.full or self._stalled_since is not None

    @property
    def full(self) -> bool:
        return len(self._outstanding) >= DESKTOP_WINDOW_FRAMES

    def sent(self, sequence: int, now: float) -> None:
        if not self._outstanding:
            self._progress = now
        self._outstanding.append(sequence)
        self._last_sent = sequence

    def resync(self, now: float) -> bool:
        """A client key-frame request declares it dropped its in-flight
        frames: stop waiting for their ACKs, but keep the ACK bounds so a
        late ACK of a dropped frame stays valid. A resync sooner than
        ``DESKTOP_RESYNC_FLOOR_SECONDS`` after the previous one is not
        applied yet, and reports so, so a client cannot switch off the
        window's back-pressure with repeated key requests; it is
        remembered and applied by ``apply_due_resync`` once the floor
        passes. Returns whether the window was resynced now."""
        if not self._floor_passed(now):
            self._pending_resync = True
            return False
        self._apply_resync(now)
        return True

    def apply_due_resync(self, now: float) -> bool:
        """Apply a remembered resync whose floor has passed. Returns
        whether it applied, so the caller asks for the key in the same
        call that applies it."""
        if not self._pending_resync or not self._floor_passed(now):
            return False
        self._apply_resync(now)
        return True

    def _floor_passed(self, now: float) -> bool:
        return self._last_resync is None or now - self._last_resync >= DESKTOP_RESYNC_FLOOR_SECONDS

    def _apply_resync(self, now: float) -> None:
        _LOG.info(
            "desktop_resynced",
            extra={
                "outstanding": len(self._outstanding),
                "stalled": self._stalled_since is not None,
            },
        )
        self._last_resync = now
        self._pending_resync = False
        self._outstanding.clear()
        self._stalled_since = None

    def acknowledge(self, value: object, now: float) -> tuple[bool, bool]:
        if (
            type(value) is not int
            or not 0 <= value <= _MAX_SEQUENCE
            or self._last_sent is None
            or value > self._last_sent
            or (self._last_ack is not None and value < self._last_ack)
        ):
            _LOG.warning(
                "desktop_invalid_ack",
                extra={
                    "ack": value if type(value) is int and 0 <= value <= _MAX_SEQUENCE else None,
                    "ack_type": type(value).__name__,
                    "last_ack": self._last_ack,
                    "last_sent": self._last_sent,
                },
            )
            return False, False
        self.blocked(now)
        if value == self._last_ack:
            return True, False
        self._last_ack = value
        count = len(self._outstanding)
        while self._outstanding and self._outstanding[0] <= value:
            self._outstanding.popleft()
        if len(self._outstanding) < count:
            self._progress = now
        if not self._outstanding and self._stalled_since is not None:
            _LOG.info(
                "desktop_resumed",
                extra={
                    "outstanding": 0,
                    "stall_seconds": now - self._stalled_since,
                },
            )
            self._stalled_since = None
            return True, True
        return True, False
