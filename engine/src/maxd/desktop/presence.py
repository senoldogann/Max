"""Whether the owner is at the Mac, from the HID idle clock (task 609).

The real-pointer path may only take the owner's pointer and keyboard while
the owner is away, so presence fails closed: an idle read that fails or
answers nothing counts as the owner being present.

Our own HID events reset the idle clock just like the owner's, so input
inside a span we noted as ours is attributed to us, not to the owner
(:func:`owner_input_at`). Spans never merge and only a short tail after a
span counts as ours, so owner input between steps is the owner's. Input
inside a span could still be the owner's, indistinguishable from ours, so
it advances the owner's known time to at least the span's end: after a
real-pointer step the owner counts as present until the away threshold
passes from the span's end with no further input.
"""

import math
import time
from collections.abc import Callable, Iterable
from typing import Protocol

#: Seconds without owner input before the owner counts as away, by default.
DEFAULT_AWAY_AFTER_SECONDS = 600

#: Seconds after our span ends in which input still counts as ours, for
#: clock granularity between posting an event and noting the span's end.
OWN_INPUT_TAIL_SECONDS = 0.05


def is_away(owner_at: float | None, now: float, away_after_s: float) -> bool:
    """Whether the owner's last input is at least ``away_after_s`` old.

    The boundary is inclusive: exactly ``away_after_s`` counts as away.
    No known owner input (``None``) is never away.
    """
    return owner_at is not None and now - owner_at >= away_after_s


def owner_input_at(
    last_input_at: float | None,
    own_spans: Iterable[tuple[float, float]],
    known: float | None,
    tail_s: float = OWN_INPUT_TAIL_SECONDS,
) -> float | None:
    """The owner's last input time, given the HID clock's last input.

    ``last_input_at`` is when the HID system last saw input from anyone.
    Input within a noted span of ours, or ``tail_s`` after it ends, is
    attributed to us; it may still have been the owner's, so the known
    owner time advances to at least that span's end. Anything else is the
    owner's, and never moves the known time back.
    """
    if last_input_at is None:
        return known
    ends = [ended for began, ended in own_spans
            if began <= last_input_at <= ended + tail_s]  # fmt: skip
    if ends:  # overlapping spans: the latest containing end decides
        latest = max(ends)
        return latest if known is None else max(known, latest)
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
        self._own_spans: list[tuple[float, float]] = []

    def away(self) -> bool:
        """Whether the owner is away now; an unreadable clock says present."""
        try:
            idle = self._idle()
        except Exception:
            return False
        if idle is None or not math.isfinite(idle) or idle < 0:
            return False
        now = self._clock()
        self._known = owner_input_at(now - idle, self._own_spans, self._known)
        if self._known is not None:
            # A span ending at or before the known time can no longer
            # change it, so the noted spans stay bounded.
            self._own_spans = [span for span in self._own_spans if span[1] > self._known]
        return is_away(self._known, now, self._away_after_s)

    def note_owner_return(self) -> None:
        self._known = self._clock()

    def note_own_input(self, began: float, ended: float) -> None:
        """Remember a span of our own HID input, so it is not the owner's.

        Spans are kept separate, never merged: owner input between two
        steps falls outside both and counts as the owner's.
        """
        self._own_spans.append((began, ended))
