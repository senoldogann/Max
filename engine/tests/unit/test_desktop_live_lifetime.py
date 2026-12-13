"""Desktop timeout and encoder slot behavior without loading native frameworks."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BoundedSemaphore

import pytest

from maxd.live.desktop_lifetime import EncodeSlot, SampleHealth
from support.waits import HANG_GUARD_SECONDS


def test_no_native_callbacks_after_a_frame_becomes_stale() -> None:
    health = SampleHealth(5)
    assert not health.stale(100)
    health.observe(101)
    assert not health.stale(105)
    health.observe(105)  # Framework can send idle rather than a new image.
    assert not health.stale(109.99)
    assert health.stale(110)


def test_return_error_and_completion_racing_release_encoder_slot_once() -> None:
    available = BoundedSemaphore(1)
    assert available.acquire(blocking=False)
    slot = EncodeSlot(available.release)
    both = Barrier(2)

    def complete() -> bool:
        both.wait(timeout=HANG_GUARD_SECONDS)
        return slot.finish()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(complete), pool.submit(complete)]
        assert sorted(result.result(timeout=HANG_GUARD_SECONDS) for result in results) == [
            False,
            True,
        ]
    assert available.acquire(blocking=False)
    assert not available.acquire(blocking=False)


def test_resync_clears_a_stalled_window_but_keeps_ack_bounds() -> None:
    """Task 412 (M53): a key-frame request after two dropped deltas clears
    the acknowledgement window even when it stalled on time, not
    fullness, without moving the ACK bounds, so stale ACKs stay valid."""
    from maxd.live.desktop_window import DesktopWindow

    window = DesktopWindow()
    window.sent(7, 1)
    window.sent(9, 1.01)
    assert window.blocked(1.6)
    window.resync(1.6)
    assert not window.blocked(1.6)
    assert window.acknowledge(7, 1.7) == (True, False)
    assert window.acknowledge(10, 1.8) == (False, False)


def test_resync_sooner_than_half_a_second_applies_once_the_floor_passes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A resync less than 0.5 s after the previous one does not reset
    the window at once, so repeated key requests cannot switch off the
    window's back-pressure; it is remembered and applies once the floor
    passes. An applied resync logs desktop_resynced with the
    outstanding count and whether it stalled."""
    from maxd.live.desktop_window import DesktopWindow

    window = DesktopWindow()
    window.sent(7, 1)
    window.sent(9, 1.01)
    assert window.blocked(1.6)
    with caplog.at_level(logging.INFO, logger="maxd.live.desktop_window"):
        assert window.resync(1.6)
        window.sent(11, 1.7)
        assert not window.resync(1.8)
        # The remembered resync has not applied yet: the frame is still
        # outstanding and the window stalls. blocked() only asks.
        assert window.blocked(2.3)
        assert window.apply_due_resync(2.3)
        assert not window.apply_due_resync(2.3)
        # Applying starts a new floor, so a resync now is remembered.
        assert not window.resync(2.3)
    assert not window.blocked(2.3)
    resynced = [r for r in caplog.records if r.getMessage() == "desktop_resynced"]
    assert [(r.__dict__["outstanding"], r.__dict__["stalled"]) for r in resynced] == [
        (2, True),
        (1, True),
    ]


def test_stalled_ack_window_rejects_bad_sequences_and_resumes_only_when_drained() -> None:
    from maxd.live.desktop_window import DesktopWindow

    window = DesktopWindow()
    window.sent(7, 1)
    window.sent(9, 1.01)
    assert window.acknowledge(10, 1.1) == (False, False)
    assert not window.blocked(1.49)
    assert window.blocked(1.5)
    assert window.acknowledge(7, 1.6) == (True, False)
    assert window.blocked(1.7)
    assert window.acknowledge(6, 1.8) == (False, False)
    assert window.acknowledge(9, 2) == (True, True)
    assert not window.blocked(2)
