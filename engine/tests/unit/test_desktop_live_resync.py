"""A remembered desktop resync: where it applies and what the sender then gets."""

import asyncio

import pytest

from maxd.live.browser import LiveSubscriptionClosed
from maxd.live.desktop import DesktopSubscription
from maxd.live.desktop_capture import DesktopLiveError
from maxd.live.desktop_window import DESKTOP_STALL_SECONDS
from support.waits import HANG_GUARD_SECONDS

_ALREADY_QUEUED_SECONDS = 1.0


def _wire(sequence: int) -> bytes:
    return sequence.to_bytes(12, "big")


async def _send(viewer: DesktopSubscription, sequence: int, key: bool) -> None:
    assert not viewer.offer(_wire(sequence), key)
    packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
    assert viewer.prepare_send(packet)


async def _remember_a_resync(viewer: DesktopSubscription, now: list[float]) -> None:
    """A key is sent, a resync applies, and a second one inside the
    floor is remembered. Leaves the clock 0.2 s after the start."""
    await _send(viewer, 1, True)
    assert viewer.resync()
    viewer.reset()  # The caller asks the hub for a key.
    now[0] += 0.2
    assert not viewer.resync()


def test_an_ack_on_a_closed_subscription_leaves_the_close_for_the_sender() -> None:
    """A close queues the sender's end. An ACK that then applies the
    remembered resync must not empty the queue: the sender still
    ends, instead of waiting for a frame that never comes."""
    now = [50.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    async def verify() -> None:
        await _remember_a_resync(viewer, now)
        viewer.close(None)
        now[0] = 50.6
        assert viewer.acknowledge(1) == (True, False)
        # The close is queued already, so this read never has to wait:
        # the short bound makes an emptied queue fail at once.
        with pytest.raises(LiveSubscriptionClosed):
            _ = await asyncio.wait_for(viewer.get_packet(), _ALREADY_QUEUED_SECONDS)

    asyncio.run(verify())


def test_late_ack_cannot_reopen_a_closed_viewer_after_a_stall() -> None:
    """Task 732: a late ACK drained the stalled window and dropped the queued end."""
    now = [50.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    async def verify() -> None:
        await _send(viewer, 1, True)
        viewer.close(None)
        now[0] += DESKTOP_STALL_SECONDS
        assert viewer.acknowledge(1) == (True, False)
        assert not viewer.needs_fresh_key()
        assert not viewer.offer(_wire(2), True)
        with pytest.raises(LiveSubscriptionClosed):
            _ = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)

    asyncio.run(verify())


def test_late_feedback_preserves_the_original_desktop_error() -> None:
    """Task 732: a closed viewer still requested a key or reported an invalid ACK."""
    viewer = DesktopSubscription(clock=lambda: 50.0)
    error = DesktopLiveError("display_asleep", "Display asleep.")

    async def verify() -> None:
        await _send(viewer, 1, True)
        assert viewer.acknowledge(2) == (False, False)
        viewer.close(error)
        assert not viewer.resync()
        assert viewer.acknowledge(2) == (True, False)
        viewer.close(None)
        with pytest.raises(DesktopLiveError) as raised:
            _ = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert raised.value is error

    asyncio.run(verify())


def test_a_delta_that_applies_the_resync_drops_the_deltas_queued_before_it() -> None:
    """Deltas queued behind a slow sender are pre-resync. When a
    later delta applies the remembered resync and asks for the key,
    they are dropped: the next packet the sender gets is the key."""
    now = [10.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    async def verify() -> None:
        await _remember_a_resync(viewer, now)
        now[0] = 10.3
        await _send(viewer, 2, True)
        now[0] = 10.45
        for sequence in range(3, 7):
            assert not viewer.offer(_wire(sequence), False)
        now[0] = 10.52
        assert viewer.offer(_wire(7), False)
        now[0] = 10.55
        assert not viewer.offer(_wire(8), True)
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert packet.wire == _wire(8)
        assert viewer.prepare_send(packet)

    asyncio.run(verify())


def test_needs_fresh_key_applies_a_remembered_resync_and_asks_once() -> None:
    """The floor can pass between two clock reads of one sender
    step, so the remembered resync can apply in needs_fresh_key
    itself: it asks for the key there, once, and the key is sent."""
    now = [30.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    async def verify() -> None:
        await _remember_a_resync(viewer, now)
        now[0] = 30.5
        assert viewer.needs_fresh_key()
        assert not viewer.needs_fresh_key()
        assert not viewer.offer(_wire(2), False)
        await _send(viewer, 3, True)

    asyncio.run(verify())


def test_a_key_frame_that_applies_the_resync_is_the_key() -> None:
    """When the frame that applies the remembered resync is itself
    a key, it is queued and no other key is asked for."""
    now = [70.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    async def verify() -> None:
        await _remember_a_resync(viewer, now)
        now[0] = 70.5
        assert not viewer.offer(_wire(2), True)
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert packet.wire == _wire(2)
        assert viewer.prepare_send(packet)
        assert not viewer.needs_fresh_key()

    asyncio.run(verify())
