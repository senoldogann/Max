"""Whether the owner is at the Mac, from the HID idle clock (task 609).

The real-pointer path may only take the owner's pointer and keyboard while
the owner is away, so presence fails closed: an idle read that fails or
answers nothing counts as the owner being present.

Our own HID events reset the idle clock just like the owner's, so input
inside a span we noted as ours is attributed to us, not to the owner
(:func:`owner_input_at`). The price: owner input during our own step is
masked until their next input after the span, which the step boundary
check then sees and lets go of the real pointer.
"""

import math
import time
from collections.abc import Callable
from typing import Protocol

#: Seconds without owner input before the owner counts as away, by default.
DEFAULT_AWAY_AFTER_SECONDS = 600


def is_away(owner_at: float | None, now: float, away_after_s: float) -> bool:
    """Whether the owner's last input is at least ``away_after_s`` old.

    The boundary is inclusive: exactly ``away_after_s`` counts as away.
    No known owner input (``None``) is never away.
    """
    return owner_at is not None and now - owner_at >= away_after_s


def owner_input_at(
    last_input_at: float | None,
    own_span: tuple[float, float] | None,
    known: float | None,
    slack_s: float = 1.0,
) -> float | None:
    """The owner's last input time, given the HID clock's last input.

    ``last_input_at`` is when the HID system last saw input from anyone.
    Input inside our own noted span (with ``slack_s`` of clock slack on
    either side) is ours, so the previously known owner time stands.
    Anything else is the owner's, and never moves the known time back.
    """
    if last_input_at is None:
        return known
    if own_span is not None and own_span[0] - slack_s <= last_input_at <= own_span[1] + slack_s:
        return known
    return last_input_at if known is None else max(known, last_input_at)


class IdleAPI(Protocol):
    """The Quartz idle-clock calls the adapter needs."""

    kCGEventSourceStateHIDSystemState: int
    kCGAnyInputEventType: int

    def CGEventSourceSecondsSinceLastEventType(self, state: int, event_type: int) -> float: ...


def idle_seconds(quartz: IdleAPI) -> float | None:
    """Seconds since the last HID input, or ``None`` when unreadable."""
    try:
        idle = float(
            quartz.CGEventSourceSecondsSinceLastEventType(
                quartz.kCGEventSourceStateHIDSystemState, quartz.kCGAnyInputEventType
            )
        )
    except Exception:
        return None
    return idle if math.isfinite(idle) and idle >= 0 else None


class OwnerPresence:
    """Tracks the owner's last input across our own real-pointer steps."""

    def __init__(
        self,
        idle: Callable[[], float | None],
        clock: Callable[[], float] = time.monotonic,
        away_after_s: float = DEFAULT_AWAY_AFTER_SECONDS,
    ) -> None:
        self._idle = idle
        self._clock = clock
        self._away_after_s = away_after_s
        self._known: float | None = None
        self._own_span: tuple[float, float] | None = None

    def away(self) -> bool:
        """Whether the owner is away now; an unreadable clock says present."""
        try:
            idle = self._idle()
        except Exception:
            return False
        if idle is None or not math.isfinite(idle) or idle < 0:
            return False
        now = self._clock()
        self._known = owner_input_at(now - idle, self._own_span, self._known)
        return is_away(self._known, now, self._away_after_s)

    def note_own_input(self, began: float, ended: float) -> None:
        """Remember a span of our own HID input, so it is not the owner's.

        A span starting within a second of the last one merges into it, so
        a batch's steps attribute as one stretch of our input.
        """
        if self._own_span is not None and began <= self._own_span[1] + 1.0:
            self._own_span = (self._own_span[0], max(self._own_span[1], ended))
        else:
            self._own_span = (began, ended)
