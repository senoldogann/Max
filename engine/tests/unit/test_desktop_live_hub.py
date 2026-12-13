"""Desktop capture is only held for active viewers; slow clients restart on a key."""

import asyncio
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
        hub = DesktopLiveHub(native.start)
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
        viewer = DesktopSubscription()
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
        hub = DesktopLiveHub(native.start)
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

        hub = DesktopLiveHub(start)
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

        hub = DesktopLiveHub(start)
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
        hub = DesktopLiveHub(start)
        viewer = await hub.subscribe(640, 480)
        await hub.unsubscribe(viewer)
        await hub.close()

    asyncio.run(verify())
    assert any(r.message == "desktop_capture_stop_timeout" and r.exc_info for r in caplog.records)
    assert not any(r.message == "desktop_capture_stopped" for r in caplog.records)
