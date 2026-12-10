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
            connect(endpoint, proxy=None) as websocket,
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


def test_desktop_capture_released_between_processes_after_disconnect(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Hold the first daemon open; a separate process must be able to capture."""
    caplog.set_level("INFO", logger="maxd.live.desktop")

    async def verify() -> None:
        async with _serve(tmp_path) as (endpoint, token), asyncio.timeout(24):
            async with connect(endpoint, proxy=None) as viewer:
                await viewer.send(json.dumps({"token": token}))
                await viewer.send(json.dumps({"watch": "desktop"}))
                for _ in range(45):
                    wire = await viewer.recv()
                    assert isinstance(wire, bytes), wire
                    frame = decode_frame(wire)
                    await viewer.send(json.dumps({"desktop_ack": frame.sequence}))
            async with asyncio.timeout(7):
                while not any(r.message == "desktop_capture_stopped" for r in caplog.records):
                    assert not any(
                        r.message.startswith("desktop_capture_stop_") and r.levelname == "WARNING"
                        for r in caplog.records
                    ), caplog.text
                    await asyncio.sleep(0.01)

            engine = Path(__file__).resolve().parents[2]
            bench = await asyncio.create_subprocess_exec(
                sys.executable,
                str(engine / "bench/live_desktop.py"),
                "--seconds",
                "2",
                cwd=engine,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output, _ = await asyncio.wait_for(bench.communicate(), 12)
                assert bench.returncode == 0, output.decode(errors="replace")
            finally:
                if bench.returncode is None:
                    bench.kill()
                    await bench.wait()

    asyncio.run(verify())
