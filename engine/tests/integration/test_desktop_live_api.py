"""Authenticated desktop selection sends an explicit permission error."""

from collections.abc import Callable
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.live.desktop import DesktopLiveHub
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture
from maxd.live.frames import FrameType, decode_frame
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
            client.websocket_connect("/v1/live") as rejected,
            pytest.raises(WebSocketDisconnect) as denied_device,
        ):
            rejected.send_json({"token": "invalid"})
            rejected.receive_json()
        assert denied_device.value.code == 4401
        assert calls == []
        with client.websocket_connect("/v1/live") as viewer:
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
    with TestClient(app) as client, client.websocket_connect("/v1/live") as viewer:
        viewer.send_json({"token": token})
        viewer.send_json({"watch": "desktop", "max_width": False})
        assert "positive integers" in viewer.receive_json()["error"]
        viewer.send_json({"watch": "desktop"})
        assert decode_frame(viewer.receive_bytes()).frame_type is FrameType.H264_KEY
        viewer.send_json({"request_key_frame": True})
        assert decode_frame(viewer.receive_bytes()).frame_type is FrameType.H264_KEY
        removed = cast(httpx.Client, client).delete(
            f"/v1/devices/{device.id}", headers={"Authorization": f"Bearer {owner}"}
        )
        assert removed.status_code == 204
        with pytest.raises(WebSocketDisconnect) as stopped:
            viewer.receive_bytes()
        assert stopped.value.code == 4401
        assert released == [True]
