"""A real WebSocket may keep accepting frames while the app stops reading."""

import asyncio
import json
import logging
import socket
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event, Thread

import pytest
import uvicorn
from websockets.asyncio.client import connect

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.live.desktop import DesktopLiveHub
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture
from maxd.live.desktop_window import DESKTOP_WINDOW_FRAMES
from maxd.live.frames import FrameType, decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.waits import HANG_GUARD_SECONDS


class _Ticker:
    def __init__(self, deliver: Callable[[DesktopPicture], None]) -> None:
        self._closed = Event()
        self._key = Event()
        self._deliver = deliver
        self._thread = Thread(target=self._pulse, daemon=True)
        self._thread.start()

    def request_key(self) -> None:
        self._key.set()

    def _pulse(self) -> None:
        while not self._closed.wait(1 / 36):
            key = self._key.is_set()
            self._key.clear()
            self._deliver(
                DesktopPicture(
                    800,
                    500,
                    time.time_ns() // 1_000_000,
                    key,
                    b"config" if key else b"",
                    b"sample",
                    1.0,
                )
            )

    def close(self) -> None:
        self._closed.set()
        self._thread.join(timeout=HANG_GUARD_SECONDS)


def _ticker_hub() -> DesktopLiveHub:
    def start(
        _size: tuple[int, int],
        deliver: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        return _Ticker(deliver)

    return DesktopLiveHub(start, time.monotonic)


@asynccontextmanager
async def _serve(
    path: Path, monkeypatch: pytest.MonkeyPatch, hub: DesktopLiveHub
) -> AsyncGenerator[tuple[str, str]]:
    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: hub)
    settings = Settings(data_dir=path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("local stall test")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, interface="asgi3", log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield f"ws://127.0.0.1:{port}/v1/live", token
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, HANG_GUARD_SECONDS)


class _StallLogged(logging.Handler):
    """Sets an asyncio event when the window logs ``desktop_stalled``."""

    def __init__(self, loop: asyncio.AbstractEventLoop, stalled: asyncio.Event) -> None:
        super().__init__(logging.INFO)
        self._loop = loop
        self._stalled = stalled

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == "desktop_stalled":
            self._loop.call_soon_threadsafe(self._stalled.set)


@asynccontextmanager
async def _stall_event() -> AsyncGenerator[asyncio.Event]:
    """Yield an event that is set once the host logs that a viewer's window
    stalled: five pictures unacknowledged for ``DESKTOP_STALL_SECONDS``."""
    stalled = asyncio.Event()
    logger = logging.getLogger("maxd.live.desktop_window")
    previous_level = logger.level
    handler = _StallLogged(asyncio.get_running_loop(), stalled)
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        yield stalled
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def test_paused_client_buffers_one_window_then_resumes_on_fresh_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="maxd.live.desktop_window")

    async def verify() -> None:
        async with (
            _serve(tmp_path, monkeypatch, _ticker_hub()) as (endpoint, token),
            connect(
                endpoint,
                proxy=None,
                max_queue=1,
                additional_headers={"X-Max-API": str(API_VERSION)},
            ) as websocket,
            asyncio.timeout(HANG_GUARD_SECONDS),
            _stall_event() as stalled,
        ):
            await websocket.send(json.dumps({"token": token}))
            await websocket.send(json.dumps({"watch": "desktop"}))

            # No reads or ACKs until the host logs the stall; Uvicorn and TCP can accept
            # much more than 5.
            await stalled.wait()
            sequences: list[int] = []
            for _ in range(DESKTOP_WINDOW_FRAMES):
                wire = await websocket.recv()
                assert isinstance(wire, bytes)
                sequences.append(decode_frame(wire).sequence)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(websocket.recv(), 0.1)
            await websocket.send(json.dumps({"desktop_ack": sequences[-2]}))
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(websocket.recv(), 0.1)

            acked_ms = time.time_ns() // 1_000_000
            await websocket.send(json.dumps({"desktop_ack": sequences[-1]}))
            wire = await asyncio.wait_for(websocket.recv(), HANG_GUARD_SECONDS)
            assert isinstance(wire, bytes)
            fresh = decode_frame(wire)
            assert fresh.frame_type is FrameType.H264_KEY
            assert fresh.sequence > sequences[-1] + 1
            # Fresh means captured after the ACK, not a picture kept from the
            # pause; how soon it came is a speed budget, not asserted here.
            assert fresh.capture_timestamp_ms >= acked_ms

    asyncio.run(verify())
    messages = [row.message for row in caplog.records]
    assert messages.count("desktop_stalled") == 1
    assert messages.count("desktop_resumed") == 1


def test_backgrounded_client_that_flushes_gets_a_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 412 (M53): a client that dropped its in-flight deltas and asks
    for a key frame gets one and keeps receiving frames; the host stops
    waiting for ACKs of the frames the client dropped."""

    async def verify() -> None:
        async with (
            _serve(tmp_path, monkeypatch, _ticker_hub()) as (endpoint, token),
            connect(
                endpoint,
                proxy=None,
                max_queue=1,
                additional_headers={"X-Max-API": str(API_VERSION)},
            ) as websocket,
            asyncio.timeout(HANG_GUARD_SECONDS),
            _stall_event() as stalled,
        ):
            await websocket.send(json.dumps({"token": token}))
            await websocket.send(json.dumps({"watch": "desktop"}))

            # No reads or ACKs until the host logs the stall: the window fills
            # and the picture stalls, as in the paused-client test.
            await stalled.wait()
            sequences: list[int] = []
            for _ in range(DESKTOP_WINDOW_FRAMES):
                wire = await websocket.recv()
                assert isinstance(wire, bytes)
                sequences.append(decode_frame(wire).sequence)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(websocket.recv(), 0.1)

            # The client flushed what it had and asks for a key frame.
            await websocket.send(json.dumps({"request_key_frame": True}))
            wire = await asyncio.wait_for(websocket.recv(), HANG_GUARD_SECONDS)
            assert isinstance(wire, bytes)
            key = decode_frame(wire)
            assert key.frame_type is FrameType.H264_KEY
            assert key.sequence > sequences[-1]

            # The stream resumes: ACK the key and another frame follows.
            await websocket.send(json.dumps({"desktop_ack": key.sequence}))
            wire = await asyncio.wait_for(websocket.recv(), HANG_GUARD_SECONDS)
            assert isinstance(wire, bytes)
            assert decode_frame(wire).sequence > key.sequence

    asyncio.run(verify())


def test_last_disconnect_releases_exclusive_capture_before_next_viewer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="maxd.live.desktop")
    from threading import Lock

    held = Lock()
    released = Event()
    starts: list[bool] = []

    class Capture(_Ticker):
        def close(self) -> None:
            super().close()
            held.release()
            released.set()

    def start(
        _size: tuple[int, int],
        deliver: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        assert held.acquire(blocking=False), "The old capture still owns the screen"
        starts.append(True)
        return Capture(deliver)

    async def verify() -> None:
        async with _serve(tmp_path, monkeypatch, DesktopLiveHub(start, time.monotonic)) as (
            endpoint,
            token,
        ):
            for _ in range(2):
                released.clear()
                async with (
                    connect(
                        endpoint, proxy=None, additional_headers={"X-Max-API": str(API_VERSION)}
                    ) as viewer,
                    asyncio.timeout(HANG_GUARD_SECONDS),
                ):
                    await viewer.send(json.dumps({"token": token}))
                    await viewer.send(json.dumps({"watch": "desktop"}))
                    wire = await viewer.recv()
                    assert isinstance(wire, bytes)
                    frame = decode_frame(wire)
                    assert frame.frame_type is FrameType.H264_KEY
                    await viewer.send(json.dumps({"desktop_ack": frame.sequence}))
                assert await asyncio.to_thread(released.wait, HANG_GUARD_SECONDS)
                assert not held.locked()
            assert starts == [True, True]  # Not a second subscription on the old source.

    asyncio.run(verify())
    messages = [row.message for row in caplog.records]
    for event in [
        "desktop_capture_started",
        "desktop_capture_stop_requested",
        "desktop_capture_stopped",
    ]:
        assert messages.count(event) == 2
