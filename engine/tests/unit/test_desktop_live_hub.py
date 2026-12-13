"""Desktop capture is only held for active viewers; slow clients restart on a key."""

import asyncio
import time
from collections.abc import Callable
from threading import Event

import pytest

from maxd.live.desktop import DesktopLiveHub, DesktopSubscription
from maxd.live.desktop_capture import DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture
from maxd.live.frames import FrameType, decode_frame
from support.waits import HANG_GUARD_SECONDS


class _Capture:
    def __init__(self) -> None:
        self.keys = 0
        self.closed = False

    def request_key(self) -> None:
        self.keys += 1

    def close(self) -> None:
        self.closed = True


class _Factory:
    def __init__(self) -> None:
        self.captures: list[_Capture] = []
        self.deliver: Callable[[DesktopPicture], None] | None = None

    def start(
        self,
        _maximum: tuple[int, int],
        deliver: Callable[[DesktopPicture], None],
        _failed: Callable[[DesktopLiveError], None],
    ) -> _Capture:
        self.deliver = deliver
        capture = _Capture()
        self.captures.append(capture)
        return capture


def test_desktop_only_captures_while_a_viewer_watches() -> None:
    async def verify() -> None:
        native = _Factory()
        hub = DesktopLiveHub(native.start, time.monotonic)
        assert not native.captures
        one = await hub.subscribe(1280, 800)
        two = await hub.subscribe(640, 400)
        assert len(native.captures) == 1
        capture = native.captures[0]
        assert capture.keys == 2
        deliver = native.deliver
        assert deliver is not None
        deliver(DesktopPicture(640, 400, 42, False, b"", b"delta", 3.0))
        deliver(DesktopPicture(640, 400, 43, True, b"config", b"key", 4.0))
        frame1, frame2 = await asyncio.wait_for(
            asyncio.gather(one.get(), two.get()), HANG_GUARD_SECONDS
        )
        assert frame1 == frame2
        assert decode_frame(frame1).frame_type is FrameType.H264_KEY
        assert list(hub.encode_samples_ms) == [3.0, 4.0]
        await hub.unsubscribe(one)
        assert not capture.closed
        await hub.unsubscribe(two)
        assert capture.closed
        await hub.close()

    asyncio.run(verify())


def test_overflow_discards_the_delta_chain_and_waits_for_a_key() -> None:
    async def verify() -> None:
        viewer = DesktopSubscription(time.monotonic)
        assert not viewer.offer(b"early delta", False)
        assert not viewer.offer(b"first key", True)
        for _ in range(4):
            assert not viewer.offer(b"queued delta", False)
        assert viewer.offer(b"overflow delta", False)
        assert not viewer.offer(b"another delta", False)
        assert not viewer.offer(b"next key", True)
        assert await asyncio.wait_for(viewer.get(), HANG_GUARD_SECONDS) == b"next key"

    asyncio.run(verify())


def test_key_request_after_dropped_deltas_resumes_with_a_key() -> None:
    """Task 412 (M53): a client key-frame request is a declared
    discontinuity: the host stops waiting for ACKs of the frames the
    client dropped, so the key frame it asked for reaches it."""

    async def verify() -> None:
        native = _Factory()
        hub = DesktopLiveHub(native.start, time.monotonic)
        viewer = await hub.subscribe(640, 400)
        deliver = native.deliver
        assert deliver is not None
        # One key, then deltas; all sent and none acknowledged.
        deliver(DesktopPicture(640, 400, 1, True, b"config", b"key", 1.0))
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert viewer.prepare_send(packet)
        for index in range(2, 6):
            deliver(DesktopPicture(640, 400, index, False, b"", b"delta", 1.0))
            packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
            assert viewer.prepare_send(packet)
        # The window is full: the next frame is dropped and the viewer is
        # in a gap, so no key offered now would reach it.
        deliver(DesktopPicture(640, 400, 6, False, b"", b"delta", 1.0))
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(viewer.get_packet(), timeout=0.1)
        # The client dropped its in-flight deltas and asks for a key frame.
        viewer.resync()
        hub.request_key(viewer)
        deliver(DesktopPicture(640, 400, 7, True, b"config", b"key", 1.0))
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert viewer.prepare_send(packet)
        assert decode_frame(packet.wire).frame_type is FrameType.H264_KEY
        # A stale ACK for a dropped frame is still inside the window's bounds.
        assert viewer.acknowledge(5) == (True, False)
        await hub.unsubscribe(viewer)
        await hub.close()

    asyncio.run(verify())


def test_cancellation_retires_a_native_start_that_completes_late() -> None:
    async def verify() -> None:
        opening = asyncio.Event()
        release = Event()
        native = _Capture()
        loop = asyncio.get_running_loop()

        def start(
            _size: tuple[int, int],
            _deliver: Callable[[DesktopPicture], None],
            _failed: Callable[[DesktopLiveError], None],
        ) -> _Capture:
            loop.call_soon_threadsafe(opening.set)
            assert release.wait(3)
            return native

        hub = DesktopLiveHub(start, time.monotonic)
        task = asyncio.create_task(hub.subscribe(480, 320))
        await asyncio.wait_for(opening.wait(), HANG_GUARD_SECONDS)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        await hub.close()
        assert native.closed

    asyncio.run(verify())


def test_desktop_start_preserves_error_posted_before_native_start_returns() -> None:
    async def verify() -> None:
        capture = _Capture()
        fault = DesktopLiveError("desktop_locked", "Unlock first.")

        def start(
            _size: tuple[int, int],
            _deliver: Callable[[DesktopPicture], None],
            failed: Callable[[DesktopLiveError], None],
        ) -> _Capture:
            failed(fault)
            return capture

        hub = DesktopLiveHub(start, time.monotonic)
        with pytest.raises(DesktopLiveError) as caught:
            await hub.subscribe(640, 480)
        assert caught.value is fault
        assert capture.closed
        await hub.close()

    asyncio.run(verify())


def test_failed_capture_stop_logs_timeout_without_claiming_success(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Capture(_Capture):
        def close(self) -> None:
            raise TimeoutError("Screen capture did not stop.")

    def start(
        _size: tuple[int, int],
        _deliver: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> _Capture:
        return Capture()

    async def verify() -> None:
        hub = DesktopLiveHub(start, time.monotonic)
        viewer = await hub.subscribe(640, 480)
        await hub.unsubscribe(viewer)
        await hub.close()

    asyncio.run(verify())
    assert any(r.message == "desktop_capture_stop_timeout" and r.exc_info for r in caplog.records)
    assert not any(r.message == "desktop_capture_stopped" for r in caplog.records)


def test_ignored_resync_is_applied_once_the_floor_passes() -> None:
    """A resync inside the 0.5 s floor is remembered: the window stays
    blocked until the floor passes, then the next frame applies the
    resync and asks the encoder for a key."""
    now = [100.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    async def send(frame: bytes, key: bool) -> None:
        assert not viewer.offer(frame, key)
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert viewer.prepare_send(packet)

    async def verify() -> None:
        await send(b"first key", True)
        now[0] = 100.4
        assert viewer.resync()
        # Five frames in flight fill the window; the next is dropped
        # and the viewer is in a gap.
        await send(b"key", True)
        for _ in range(4):
            await send(b"delta", False)
        assert not viewer.offer(b"dropped delta", False)
        # Inside the floor: remembered, and no key is requested now.
        now[0] = 100.6
        assert not viewer.resync()
        now[0] = 100.7
        assert not viewer.offer(b"still blocked delta", False)
        # The floor passes: the remembered resync unblocks the
        # window and this frame asks for the owed key.
        now[0] = 100.9
        assert viewer.offer(b"delta after the floor", False)
        assert not viewer.offer(b"owed key", True)
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert packet.wire == b"owed key"

    asyncio.run(verify())


def test_asking_after_every_frame_forces_one_key_per_floor() -> None:
    """An ignored resync does not ask for a key; the key is forced
    once, when the remembered resync applies. A client asking after
    every frame gets one forced resync key per floor interval."""
    now = [200.0]
    native = _Factory()
    hub = DesktopLiveHub(native.start, clock=lambda: now[0])

    async def verify() -> None:
        viewer = await hub.subscribe(640, 400)
        capture = native.captures[0]
        deliver = native.deliver
        assert deliver is not None
        baseline = capture.keys
        # The first ask applies and forces one key.
        assert viewer.resync()
        hub.request_key(viewer)
        assert capture.keys == baseline + 1
        deliver(DesktopPicture(640, 400, 1, True, b"config", b"key", 1.0))
        await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        # Asks inside the floor, a frame after each: none forces a key.
        for step in range(1, 5):
            now[0] = 200.0 + step / 10
            if viewer.resync():
                hub.request_key(viewer)
            deliver(DesktopPicture(640, 400, 1 + step, False, b"", b"delta", 1.0))
            await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
            assert capture.keys == baseline + 1
        # The floor passes: the next frame applies the remembered
        # resync and forces the key once; the key frame is queued.
        now[0] = 200.5
        deliver(DesktopPicture(640, 400, 9, False, b"", b"delta", 1.0))
        deliver(DesktopPicture(640, 400, 10, True, b"config", b"key", 1.0))
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert decode_frame(packet.wire).frame_type is FrameType.H264_KEY
        assert capture.keys == baseline + 2
        # The following frame forces no further key.
        deliver(DesktopPicture(640, 400, 11, False, b"", b"delta", 1.0))
        await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert capture.keys == baseline + 2
        # The applied resync is not remembered any more: with no new
        # ask, a delta after a later floor is sent, not dropped for
        # another forced key.
        for moment, sequence in ((201.0, 12), (201.6, 14)):
            now[0] = moment
            deliver(DesktopPicture(640, 400, sequence, False, b"", b"delta", 1.0))
            deliver(DesktopPicture(640, 400, sequence + 1, True, b"config", b"key", 1.0))
            packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
            assert decode_frame(packet.wire).frame_type is not FrameType.H264_KEY
            await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
            assert capture.keys == baseline + 2
        await hub.unsubscribe(viewer)
        await hub.close()

    asyncio.run(verify())


def test_remembered_resync_applied_by_acknowledge_asks_for_a_key() -> None:
    """An ACK after the floor passes applies the remembered resync
    and asks for the key in that same call, once."""
    now = [300.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    def wire(sequence: int) -> bytes:
        return sequence.to_bytes(12, "big")

    async def send(sequence: int, key: bool) -> None:
        assert not viewer.offer(wire(sequence), key)
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert viewer.prepare_send(packet)

    async def verify() -> None:
        await send(1, True)
        now[0] = 300.1
        assert viewer.resync()
        viewer.reset()  # The caller asks the hub for a key.
        # Five frames in flight fill the window; the next is dropped.
        await send(2, True)
        for sequence in range(3, 7):
            await send(sequence, False)
        assert not viewer.offer(wire(7), False)
        # Inside the floor: remembered, and no key is requested now.
        now[0] = 300.3
        assert not viewer.resync()
        # The floor passes and an ACK applies the remembered resync:
        # it asks for the key, and no second ask follows.
        now[0] = 300.6
        assert viewer.acknowledge(6) == (True, True)
        viewer.reset()  # The caller asks the hub for a key.
        assert not viewer.needs_fresh_key()
        await send(8, True)
        assert viewer.acknowledge(8) == (True, False)
        await send(9, False)

    asyncio.run(verify())


def test_remembered_resync_applied_by_prepare_send_asks_for_a_key() -> None:
    """Queued deltas behind the sender do not go out when the floor
    passes: prepare_send applies the remembered resync, drops the
    queued deltas, and the sender asks for the key through
    needs_fresh_key. The key is sent and the window is not blocked."""
    now = [400.0]
    viewer = DesktopSubscription(clock=lambda: now[0])

    def wire(sequence: int) -> bytes:
        return sequence.to_bytes(12, "big")

    async def send(sequence: int, key: bool) -> bytes:
        assert not viewer.offer(wire(sequence), key)
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert viewer.prepare_send(packet)
        return packet.wire

    async def verify() -> None:
        await send(1, True)
        now[0] = 400.1
        assert viewer.resync()
        viewer.reset()  # The caller asks the hub for a key.
        # Inside the floor: remembered, and no key is requested now.
        now[0] = 400.3
        assert not viewer.resync()
        now[0] = 400.45
        await send(2, True)
        # Deltas queue behind a sender that has not drained them.
        now[0] = 400.5
        for sequence in range(3, 8):
            assert not viewer.offer(wire(sequence), False)
        # The floor passes while the sender drains: the first queued
        # delta is not sent, the queue is dropped, and the sender
        # asks for the key.
        now[0] = 400.65
        packet = await asyncio.wait_for(viewer.get_packet(), HANG_GUARD_SECONDS)
        assert packet.wire == wire(3)
        assert not viewer.prepare_send(packet)
        assert viewer.needs_fresh_key()
        assert not viewer.needs_fresh_key()
        # The key is the next packet sent, and deltas follow it.
        assert await send(8, True) == wire(8)
        assert await send(9, False) == wire(9)

    asyncio.run(verify())
