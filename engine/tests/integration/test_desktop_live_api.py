"""Authenticated desktop selection sends an explicit permission error."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.live.desktop import DesktopLiveHub
from maxd.live.desktop_capture import DesktopCapture, DesktopLiveError
from maxd.live.desktop_frames import DesktopPicture
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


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
