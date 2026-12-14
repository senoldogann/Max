"""A desktop viewer's drop state as one phase, and its transitions.

The viewer is in exactly one phase. Each entry point asks a pure function
what the next phase is and what to do with the queue this call, so the
transitions live in one place and can be read as a table.

The three booleans this replaces could spell four states the viewer can
never be in (a gap while streaming, a closed viewer that still asks for
a key, a viewer holding a key it queued and calling itself closed), and
every entry point checked a different subset of them.

A step is one int: the phase in the low bits and the actions above it.
The frame path builds one small int per call, which Python keeps in its
small-int cache, so it allocates nothing.
"""

from enum import IntEnum

_MASK = 0b11
ASK_KEY = 0b100
TAKE_FRAME = 0b1000
SEND_PACKET = 0b10000
CLEAR_QUEUE = 0b100000


class DesktopFeed(IntEnum):
    """What the viewer's queue will accept, and what its client can decode."""

    AWAITING_KEY = 0
    STREAMING = 1
    GAP = 2
    CLOSED = 3


def step(phase: DesktopFeed, actions: int = 0) -> int:
    return int(phase) | actions


def next_phase(value: int) -> DesktopFeed:
    return DesktopFeed(value & _MASK)


def asks_key(value: int) -> bool:
    return bool(value & ASK_KEY)


def takes_frame(value: int) -> bool:
    return bool(value & TAKE_FRAME)


def sends(value: int) -> bool:
    return bool(value & SEND_PACKET)


def clears_queue(value: int) -> bool:
    return bool(value & CLEAR_QUEUE)


def offering(current: DesktopFeed, *, key: bool, blocked: bool, apply_due: bool, full: bool) -> int:
    """A picture arrived from the shared encoder.

    `apply_due` says the window applied a remembered resync in this call,
    so the queue holds pre-resync frames and is cleared. A frame is
    taken unless the viewer awaits a key and this is not one, or the drop
    keeps it out.
    """
    if current is DesktopFeed.CLOSED:
        return step(current)
    if apply_due:
        # Cleared for the key that follows; a key frame is itself the key.
        if key:
            return step(DesktopFeed.STREAMING, TAKE_FRAME | CLEAR_QUEUE)
        return step(DesktopFeed.AWAITING_KEY, ASK_KEY | CLEAR_QUEUE)
    if blocked or current is DesktopFeed.GAP:
        return step(DesktopFeed.GAP, CLEAR_QUEUE)
    if full:
        if key:
            return step(DesktopFeed.STREAMING, TAKE_FRAME | CLEAR_QUEUE)
        return step(DesktopFeed.AWAITING_KEY, ASK_KEY | CLEAR_QUEUE)
    if current is DesktopFeed.AWAITING_KEY and not key:
        return step(current)
    return step(DesktopFeed.STREAMING, TAKE_FRAME)


def sending(current: DesktopFeed, *, blocked: bool, apply_due: bool, stale: bool) -> int:
    """The sender looked at the next packet.

    A packet that applies the resync, a blocked window and a stale packet
    all leave a gap, so the sender asks for a key instead of sending
    deltas into a window the client has dropped.
    """
    if current is DesktopFeed.CLOSED:
        return step(current)
    if apply_due or blocked or stale:
        return step(DesktopFeed.GAP, CLEAR_QUEUE)
    return step(current, SEND_PACKET)


def asking(current: DesktopFeed, *, apply_due: bool, unblocked: bool) -> int:
    """The sender asked whether it must wait for a key.

    Applying the remembered resync always asks for the key, and so does a
    gap once the window is unblocked: both need a key before a delta can
    go out again.
    """
    if current is DesktopFeed.CLOSED:
        return step(current)
    if apply_due:
        return step(DesktopFeed.AWAITING_KEY, ASK_KEY | CLEAR_QUEUE)
    if current is DesktopFeed.GAP and unblocked:
        return step(DesktopFeed.AWAITING_KEY, ASK_KEY)
    return step(current)


def resyncing(current: DesktopFeed, *, applied: bool) -> int:
    """The client asked for a key. A gap loses its reason to wait."""
    if applied and current is DesktopFeed.GAP:
        return step(DesktopFeed.AWAITING_KEY)
    return step(current)


def acking(current: DesktopFeed, *, applied: bool, valid: bool) -> int:
    """An ACK arrived, and the window applied a remembered resync.

    The caller asks for the key, so the viewer awaits it; nothing is
    emptied here, because a closed viewer keeps the end it queued for
    its sender.
    """
    if applied and valid and current is not DesktopFeed.CLOSED:
        return step(DesktopFeed.AWAITING_KEY, ASK_KEY)
    return step(current)


def resetting(current: DesktopFeed) -> int:
    """The hub asks the encoder for a key: the queue goes. A closed
    viewer stays closed."""
    if current is DesktopFeed.CLOSED:
        return step(current)
    return step(DesktopFeed.AWAITING_KEY, CLEAR_QUEUE)


def closing(current: DesktopFeed) -> int:
    return step(DesktopFeed.CLOSED, CLEAR_QUEUE)


def dropping() -> int:
    """A frame was dropped: the queue goes and only a key restarts it."""
    return step(DesktopFeed.GAP, CLEAR_QUEUE)
