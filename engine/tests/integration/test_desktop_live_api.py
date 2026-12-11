"""Authenticated desktop selection sends an explicit permission error."""

import asyncio
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.live.desktop import DesktopLiveHub, DesktopPacket, DesktopSubscription
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture
from maxd.live.frames import FrameType, decode_frame
from maxd.pairing.sessions import DeviceSessions
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token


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

    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(denied))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with TestClient(app) as client:
        with (
            client.websocket_connect("/v1/live", headers={"X-Max-API": "3"}) as rejected,
            pytest.raises(WebSocketDisconnect) as denied_device,
        ):
            rejected.send_json({"token": "invalid"})
            rejected.receive_json()
        assert denied_device.value.code == 4401
        assert calls == []
        with client.websocket_connect("/v1/live", headers={"X-Max-API": "3"}) as viewer:
            viewer.send_json({"token": token})
            viewer.send_json({"watch": "desktop", "max_width": 800})
            assert viewer.receive_json() == {
                "code": "screen_recording_required",
                "error": "Allow Screen Recording for Max.",
            }
            with pytest.raises(WebSocketDisconnect) as ended:
                viewer.receive_json()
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

    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    store = DeviceTokenStore(settings.database_path)
    owner = ensure_local_token(store, tmp_path).read_text(encoding="utf-8").strip()
    token = store.create_device_token("desktop live test")
    device = store.lookup(token)
    assert device is not None
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": "3"}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop", "max_width": False})
        assert "positive integers" in viewer.receive_json()["error"]
        viewer.send_json({"watch": "desktop"})
        assert decode_frame(viewer.receive_bytes()).frame_type is FrameType.H264_KEY
        viewer.send_json({"request_key_frame": True})
        assert decode_frame(viewer.receive_bytes()).frame_type is FrameType.H264_KEY
        removed = cast(httpx.Client, client).delete(
            f"/v1/devices/{device.id}",
            headers={"X-Max-API": "3", "Authorization": f"Bearer {owner}"},
        )
        assert removed.status_code == 204
        with pytest.raises(WebSocketDisconnect) as stopped:
            viewer.receive_bytes()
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
    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": "3"}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop"})
        assert viewer.receive_json() == {
            "code": "desktop_unavailable",
            "error": "Desktop is unavailable.",
        }
        with pytest.raises(WebSocketDisconnect) as stopped:
            viewer.receive_bytes()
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
    monkeypatch.setattr("maxd.api.app.desktop_hub", lambda: DesktopLiveHub(fake))
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with (
        TestClient(app) as client,
        client.websocket_connect("/v1/live", headers={"X-Max-API": "3"}) as viewer,
    ):
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop"})
        assert decode_frame(viewer.receive_bytes()).sequence == 1
        viewer.send_json({"desktop_ack": bad_ack})
        with pytest.raises(WebSocketDisconnect) as stopped:
            viewer.receive_bytes()
        assert stopped.value.code == 1008
    # Starlette's portal can cancel the app immediately after receiving the close.
    # Check ordering at the send boundary, not after the test thread sees the frame.
    assert active_at_close == [set()]
    assert any(
        item.message == "desktop_invalid_ack" and getattr(item, "last_sent", None) == 1
        for item in caplog.records
    )
