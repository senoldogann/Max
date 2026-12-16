"""Authenticated desktop selection sends an explicit permission error."""

import asyncio
import time
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.live.desktop import DesktopLiveHub, DesktopPacket, DesktopSubscription
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture
from maxd.live.frames import FrameType, decode_frame
from maxd.pairing.sessions import DeviceSessions
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token

#: Bound for one socket receive in this file. The frames are produced
#: in-process, so a receive that has not answered in this long is a
#: missing frame, not a slow machine; the test fails naming the frame
#: it waited for instead of hanging until the runner's job limit
#: (task 513, found by the re-check of task 469).
RECEIVE_TIMEOUT_SECONDS = 5.0


def receive[T](read: Callable[[], T], waiting_for: str) -> T:
    """Run one blocking socket receive with a bound.

    Starlette's test socket has no receive timeout, so the read runs
    in a worker thread; on timeout the worker is left behind (it is
    blocked on a socket the test is about to close) and the failure
    names the frame that never came.
    """
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(read).result(timeout=RECEIVE_TIMEOUT_SECONDS)
    except FutureTimeoutError:
        raise AssertionError(
            f"timed out after {RECEIVE_TIMEOUT_SECONDS:g}s waiting for {waiting_for}"
        ) from None
    finally:
        pool.shutdown(wait=False)


def test_desktop_permission_error_is_typed_and_capture_is_lazy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[int, int]] = []

    def denied(
        size: tuple[int, int],
        _deliver: Callable[[DesktopPicture], None],
        _failed: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        calls.append(size)
        raise DesktopLiveError("screen_recording_required", "Allow Screen Recording for Max.")

    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(denied, time.monotonic))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with TestClient(app) as client:
        with (
            client.websocket_connect(
                "/v1/live", headers={"X-Max-API": str(API_VERSION)}
            ) as rejected,
            pytest.raises(WebSocketDisconnect) as denied_device,
        ):
            rejected.send_json({"token": "invalid"})
            receive(rejected.receive_json, "the invalid-token rejection")
        assert denied_device.value.code == 4401
        assert calls == []
        with client.websocket_connect(
            "/v1/live", headers={"X-Max-API": str(API_VERSION)}
        ) as viewer:
            viewer.send_json({"token": token})
            viewer.send_json({"watch": "desktop", "max_width": 800})
            assert receive(viewer.receive_json, "the screen-recording error") == {
                "code": "screen_recording_required",
                "error": "Allow Screen Recording for Max.",
            }
            with pytest.raises(WebSocketDisconnect) as ended:
                receive(viewer.receive_json, "the close after the permission error")
            assert ended.value.code == 4501
        assert calls == [(800, 800)]


def test_device_revocation_ends_a_desktop_watch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    released: list[bool] = []

    class Capture:
        def __init__(self, send: Callable[[DesktopPicture], None]) -> None:
            self.send = send

        def request_key(self) -> None:
            self.send(DesktopPicture(800, 500, 42, True, b"config", b"key", 4.0))

        def close(self) -> None:
            released.append(True)

    def fake(
        _size: tuple[int, int],
        send: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        return Capture(send)

    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake, time.monotonic))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    store = DeviceTokenStore(settings.database_path)
    owner = ensure_local_token(store, tmp_path).read_text(encoding="utf-8").strip()
    token = store.create_device_token("desktop live test")
    device = store.lookup(token)
    assert device is not None
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop", "max_width": False})
        assert "positive integers" in receive(viewer.receive_json, "the max_width error")["error"]
        viewer.send_json({"watch": "desktop"})
        assert (
            decode_frame(receive(viewer.receive_bytes, "the first key frame")).frame_type
            is FrameType.H264_KEY
        )
        viewer.send_json({"request_key_frame": True})
        assert (
            decode_frame(receive(viewer.receive_bytes, "the requested key frame")).frame_type
            is FrameType.H264_KEY
        )
        removed = cast(httpx.Client, client).delete(
            f"/v1/devices/{device.id}",
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {owner}"},
        )
        assert removed.status_code == 204
        with pytest.raises(WebSocketDisconnect) as stopped:
            receive(viewer.receive_bytes, "the close after revocation")
        assert stopped.value.code == 4401
        assert released == [True]


def test_unexpected_desktop_sender_failure_closes_and_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake(
        _size: tuple[int, int],
        _send: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        class Capture:
            def request_key(self) -> None:
                pass

            def close(self) -> None:
                released.append(True)

        return Capture()

    async def broken(_viewer: DesktopSubscription) -> DesktopPacket:
        raise RuntimeError("synthetic encoder failure")

    released: list[bool] = []
    monkeypatch.setattr(DesktopSubscription, "get_packet", broken)
    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake, time.monotonic))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop"})
        assert receive(viewer.receive_json, "the desktop-unavailable error") == {
            "code": "desktop_unavailable",
            "error": "Desktop is unavailable.",
        }
        with pytest.raises(WebSocketDisconnect) as stopped:
            receive(viewer.receive_bytes, "the close after the sender failure")
        assert stopped.value.code == 4501
    assert released == [True]
    assert any(item.message == "live_sender_failed" and item.exc_info for item in caplog.records)


@pytest.mark.parametrize("bad_ack", [True, "1", 0.1, -1, 2**64, 6])
def test_bad_desktop_ack_closes_socket(
    bad_ack: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Capture:
        def __init__(self, send: Callable[[DesktopPicture], None]) -> None:
            self.send = send

        def request_key(self) -> None:
            self.send(DesktopPicture(800, 500, 42, True, b"config", b"key", 4.0))

        def close(self) -> None:
            pass

    def fake(
        _size: tuple[int, int],
        send: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        return Capture(send)

    active_watches: set[int] = set()
    active_at_close: list[set[int]] = []
    watch = DeviceSessions.watch
    close = WebSocket.close

    @contextmanager
    def track_watch(sessions: DeviceSessions, device_id: int) -> Generator[asyncio.Event]:
        with watch(sessions, device_id) as revoked:
            active_watches.add(device_id)
            try:
                yield revoked
            finally:
                active_watches.remove(device_id)

    async def close_after_check(
        websocket: WebSocket, code: int = 1000, reason: str | None = None
    ) -> None:
        if code == 1008:
            active_at_close.append(active_watches.copy())
        await close(websocket, code, reason)

    monkeypatch.setattr(DeviceSessions, "watch", track_watch)
    monkeypatch.setattr(WebSocket, "close", close_after_check)
    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake, time.monotonic))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop"})
        assert decode_frame(receive(viewer.receive_bytes, "the first key frame")).sequence == 1
        viewer.send_json({"desktop_ack": bad_ack})
        with pytest.raises(WebSocketDisconnect) as stopped:
            receive(viewer.receive_bytes, "the close after the bad ack")
        assert stopped.value.code == 1008
    # Starlette's portal can cancel the app immediately after receiving the close.
    # Check ordering at the send boundary, not after the test thread sees the frame.
    assert active_at_close == [set()]
    assert any(
        item.message == "desktop_invalid_ack" and getattr(item, "last_sent", None) == 1
        for item in caplog.records
    )


def test_two_key_frame_requests_inside_the_floor_ask_for_one_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two request_key_frame messages inside the resync floor ask the
    capture for one key; the second key is asked for when the floor
    passes and the next frame applies the remembered resync."""
    now = [500.0]

    class Capture:
        def __init__(self, send: Callable[[DesktopPicture], None]) -> None:
            self.send = send
            self.keys = 0

        def request_key(self) -> None:
            self.keys += 1
            self.send(DesktopPicture(800, 500, 42, True, b"config", b"key", 4.0))

        def close(self) -> None:
            pass

    captures: list[Capture] = []

    def fake(
        _size: tuple[int, int],
        send: Callable[[DesktopPicture], None],
        _fail: Callable[[DesktopLiveError], None],
    ) -> DesktopCapture:
        capture = Capture(send)
        captures.append(capture)
        return capture

    monkeypatch.setattr(
        "maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake, clock=lambda: now[0])
    )
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop"})
        assert decode_frame(receive(viewer.receive_bytes, "the first key frame")).sequence == 1
        capture = captures[0]
        assert capture.keys == 1
        # The first request applies and asks for one key.
        viewer.send_json({"request_key_frame": True})
        assert decode_frame(receive(viewer.receive_bytes, "the second key frame")).sequence == 2
        assert capture.keys == 2
        # The second request is inside the floor: no key is asked
        # for. The error reply proves both requests were handled.
        now[0] = 500.2
        viewer.send_json({"request_key_frame": True})
        viewer.send_json({})
        assert "error" in receive(
            viewer.receive_json, "the error reply proving both requests were handled"
        )
        assert capture.keys == 2
        # The floor passes: the next frame applies the remembered
        # resync and the second key is asked for and sent.
        now[0] = 500.8
        capture.send(DesktopPicture(800, 500, 43, False, b"", b"delta", 4.0))
        frame = decode_frame(receive(viewer.receive_bytes, "the key frame after the resync floor"))
        assert frame.frame_type is FrameType.H264_KEY
        assert frame.sequence == 4
        assert capture.keys == 3
