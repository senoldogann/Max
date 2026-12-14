"""The desktop viewer's phase, one row per entry point and condition.

These read the transitions alone, with no viewer and no clock, so every
combination that used to be three booleans is a row in a table.
"""

import pytest

from maxd.live.desktop_feed import (
    DesktopFeed,
    acking,
    asking,
    asks_key,
    clears_queue,
    closing,
    dropping,
    next_phase,
    offering,
    resetting,
    resyncing,
    sending,
    sends,
    takes_frame,
)

_AWAITING = DesktopFeed.AWAITING_KEY
_STREAMING = DesktopFeed.STREAMING
_GAP = DesktopFeed.GAP
_CLOSED = DesktopFeed.CLOSED
# The phase, and the four actions a step can ask the caller to do.
_Expected = tuple[DesktopFeed, bool, bool, bool, bool]


def _row(value: int) -> _Expected:
    return (
        next_phase(value),
        asks_key(value),
        takes_frame(value),
        sends(value),
        clears_queue(value),
    )


@pytest.mark.parametrize(
    ("current", "key", "blocked", "apply_due", "full", "expected"),
    [
        # A closed viewer refuses everything and asks for nothing.
        (_CLOSED, True, False, True, True, (_CLOSED, False, False, False, False)),
        # Only a key leaves AWAITING_KEY.
        (_AWAITING, False, False, False, False, (_AWAITING, False, False, False, False)),
        (_AWAITING, True, False, False, False, (_STREAMING, False, True, False, False)),
        # A streaming viewer takes deltas too.
        (_STREAMING, False, False, False, False, (_STREAMING, False, True, False, False)),
        # A gap keeps every frame out, key or not, and empties the queue.
        (_GAP, True, False, False, False, (_GAP, False, False, False, True)),
        (_GAP, False, False, False, False, (_GAP, False, False, False, True)),
        # A blocked window drops the frame.
        (_STREAMING, False, True, False, False, (_GAP, False, False, False, True)),
        # The drop wins over fullness: this is one of the states the
        # booleans could spell and the phase cannot.
        (_STREAMING, True, True, False, True, (_GAP, False, False, False, True)),
        # A due resync empties the queue for the key it asks for.
        (_AWAITING, False, False, True, False, (_AWAITING, True, False, False, True)),
        (_STREAMING, False, False, True, False, (_AWAITING, True, False, False, True)),
        # The frame that applies it may be that key.
        (_GAP, True, False, True, False, (_STREAMING, False, True, False, True)),
        # A full queue is emptied for the key that follows.
        (_STREAMING, False, False, False, True, (_AWAITING, True, False, False, True)),
        (_STREAMING, True, False, False, True, (_STREAMING, False, True, False, True)),
    ],
)
def test_offering(
    current: DesktopFeed,
    key: bool,
    blocked: bool,
    apply_due: bool,
    full: bool,
    expected: _Expected,
) -> None:
    value = offering(current, key=key, blocked=blocked, apply_due=apply_due, full=full)
    assert _row(value) == expected


@pytest.mark.parametrize(
    ("current", "blocked", "apply_due", "stale", "expected"),
    [
        (_CLOSED, True, True, True, (_CLOSED, False, False, False, False)),
        (_STREAMING, False, False, False, (_STREAMING, False, False, True, False)),
        # A packet the client dropped, a blocked window and a packet that
        # waited too long all leave a gap the sender asks a key for.
        (_STREAMING, False, True, False, (_GAP, False, False, False, True)),
        (_STREAMING, True, False, False, (_GAP, False, False, False, True)),
        (_STREAMING, False, False, True, (_GAP, False, False, False, True)),
    ],
)
def test_sending(
    current: DesktopFeed,
    blocked: bool,
    apply_due: bool,
    stale: bool,
    expected: _Expected,
) -> None:
    value = sending(current, blocked=blocked, apply_due=apply_due, stale=stale)
    assert _row(value) == expected


@pytest.mark.parametrize(
    ("current", "apply_due", "unblocked", "expected"),
    [
        (_CLOSED, True, True, (_CLOSED, False, False, False, False)),
        (_STREAMING, False, False, (_STREAMING, False, False, False, False)),
        # Applying the remembered resync asks for the key and empties the
        # queue, whatever phase the viewer is in.
        (_STREAMING, True, False, (_AWAITING, True, False, False, True)),
        (_GAP, True, True, (_AWAITING, True, False, False, True)),
        # A gap that can send again asks once, and keeps the queue.
        (_GAP, False, True, (_AWAITING, True, False, False, False)),
        (_GAP, False, False, (_GAP, False, False, False, False)),
    ],
)
def test_asking(
    current: DesktopFeed,
    apply_due: bool,
    unblocked: bool,
    expected: tuple[DesktopFeed, bool, bool, bool, bool],
) -> None:
    value = asking(current, apply_due=apply_due, unblocked=unblocked)
    assert _row(value) == expected


@pytest.mark.parametrize(
    ("current", "applied", "expected"),
    [
        (_GAP, True, (_AWAITING, False, False, False, False)),
        (_STREAMING, True, (_STREAMING, False, False, False, False)),
        (_GAP, False, (_GAP, False, False, False, False)),
        (_CLOSED, True, (_CLOSED, False, False, False, False)),
    ],
)
def test_resyncing(
    current: DesktopFeed, applied: bool, expected: tuple[DesktopFeed, bool, bool, bool, bool]
) -> None:
    value = resyncing(current, applied=applied)
    assert _row(value) == expected


@pytest.mark.parametrize(
    ("current", "applied", "valid", "expected"),
    [
        (_AWAITING, True, True, (_AWAITING, True, False, False, False)),
        (_STREAMING, True, True, (_AWAITING, True, False, False, False)),
        # An invalid ACK asks for nothing, and a closed viewer stays
        # closed so its sender still gets the end it queued.
        (_STREAMING, True, False, (_STREAMING, False, False, False, False)),
        (_CLOSED, True, True, (_CLOSED, False, False, False, False)),
        (_STREAMING, False, True, (_STREAMING, False, False, False, False)),
    ],
)
def test_acking(
    current: DesktopFeed,
    applied: bool,
    valid: bool,
    expected: tuple[DesktopFeed, bool, bool, bool, bool],
) -> None:
    value = acking(current, applied=applied, valid=valid)
    assert _row(value) == expected


def test_resetting_empties_the_queue_but_does_not_reopen_a_closed_viewer() -> None:
    assert _row(resetting(_STREAMING)) == (_AWAITING, False, False, False, True)
    assert _row(resetting(_GAP)) == (_AWAITING, False, False, False, True)
    assert _row(resetting(_CLOSED)) == (_CLOSED, False, False, False, False)


def test_closing_empties_the_queue_and_stays_closed() -> None:
    assert _row(closing(_STREAMING)) == (_CLOSED, False, False, False, True)
    assert _row(closing(_CLOSED)) == (_CLOSED, False, False, False, True)


def test_dropping_leaves_a_gap_with_an_empty_queue() -> None:
    assert _row(dropping()) == (_GAP, False, False, False, True)


def test_the_phase_has_exactly_the_four_values_the_viewer_can_be_in() -> None:
    assert [phase.value for phase in DesktopFeed] == [0, 1, 2, 3]
    for phase in DesktopFeed:
        assert next_phase(int(phase)) is phase
