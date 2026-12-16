"""Run in an unlocked Mac test session with Screen Recording granted."""

import asyncio
import json
import os
import socket
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import pytest
import uvicorn
from websockets.asyncio.client import connect

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.live.desktop_frames import unpack_key_payload
from maxd.live.frames import FrameType, StreamKind, decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(
        sys.platform != "darwin" or os.environ.get("MAX_RUN_DESKTOP_LIVE") != "1",
        reason="an unlocked, Screen Recording-enabled Mac test session must opt in",
    ),
]


@asynccontextmanager
async def _serve(data: Path) -> AsyncGenerator[tuple[str, str]]:
    settings = Settings(data_dir=data)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop live test")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = cast(tuple[str, int], sock.getsockname())[1]
        server = uvicorn.Server(uvicorn.Config(app, interface="asgi3", log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield f"ws://127.0.0.1:{port}/v1/live", token
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 8)


def test_desktop_live_starts_key_then_deltas_and_can_refresh_key(tmp_path: Path) -> None:
    async def verify() -> None:
        async with (
            _serve(tmp_path) as (endpoint, token),
            connect(
                endpoint, proxy=None, additional_headers={"X-Max-API": str(API_VERSION)}
            ) as websocket,
            asyncio.timeout(14),
        ):
            await websocket.send(json.dumps({"token": token}))
            await websocket.send(json.dumps({"watch": "desktop"}))
            message = await websocket.recv()
            assert isinstance(message, bytes), message
            first = decode_frame(message)
            config, unit = unpack_key_payload(first.payload)
            assert first.stream is StreamKind.DESKTOP
            assert first.frame_type is FrameType.H264_KEY
            assert config[0] == 1 and config[4] & 3 == 3 and unit
            previous = first.sequence
            await websocket.send(json.dumps({"desktop_ack": previous}))
            for _ in range(3):
                message = await websocket.recv()
                assert isinstance(message, bytes), message
                frame = decode_frame(message)
                assert frame.stream is StreamKind.DESKTOP
                assert frame.frame_type is FrameType.H264_DELTA
                assert frame.sequence == previous + 1
                assert (frame.width, frame.height) == (first.width, first.height)
                assert frame.capture_timestamp_ms >= first.capture_timestamp_ms
                previous = frame.sequence
                await websocket.send(json.dumps({"desktop_ack": previous}))
            await websocket.send(json.dumps({"request_key_frame": True}))
            for _ in range(20):
                message = await websocket.recv()
                assert isinstance(message, bytes), message
                frame = decode_frame(message)
                await websocket.send(json.dumps({"desktop_ack": frame.sequence}))
                if frame.frame_type is FrameType.H264_KEY:
                    assert unpack_key_payload(frame.payload)[0] == config
                    return
            pytest.fail("The encoder did not answer the key-frame request.")

    asyncio.run(verify())


def test_desktop_capture_restarts_after_each_last_disconnect(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The same daemon can serve a fresh viewer after releasing the native capture."""
    caplog.set_level("INFO", logger="maxd.live.desktop")

    async def verify() -> None:
        async with _serve(tmp_path) as (endpoint, token), asyncio.timeout(25):
            previous = 0
            for cycle in range(1, 4):
                async with connect(
                    endpoint, proxy=None, additional_headers={"X-Max-API": str(API_VERSION)}
                ) as viewer:
                    await viewer.send(json.dumps({"token": token}))
                    await viewer.send(json.dumps({"watch": "desktop"}))
                    wire = await asyncio.wait_for(viewer.recv(), timeout=1)
                    assert isinstance(wire, bytes), wire
                    frame = decode_frame(wire)
                    assert frame.stream is StreamKind.DESKTOP
                    assert frame.frame_type is FrameType.H264_KEY
                    assert frame.sequence > previous
                    previous = frame.sequence
                    await viewer.send(json.dumps({"desktop_ack": previous}))
                await _wait_for_capture_stop(caplog, cycle)

    asyncio.run(verify())
    starts = [row for row in caplog.records if row.message == "desktop_capture_started"]
    assert len(starts) == 3
    assert all(getattr(row, "viewer_count", None) == 1 for row in starts)


async def _wait_for_capture_stop(caplog: pytest.LogCaptureFixture, cycle: int) -> None:
    async with asyncio.timeout(7):
        while True:
            stopped = [row for row in caplog.records if row.message == "desktop_capture_stopped"]
            if len(stopped) == cycle:
                assert getattr(stopped[-1], "viewer_count", None) == 0
                assert getattr(stopped[-1], "duration_ms", -1) >= 0
                return
            assert not any(
                row.message.startswith("desktop_capture_stop_") and row.levelname == "WARNING"
                for row in caplog.records
            ), caplog.text
            await asyncio.sleep(0.01)
