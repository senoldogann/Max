"""Speed budget: a fresh desktop live frame within 500 ms after a stalled viewer resumes.

Run in an unlocked Mac session with Screen Recording granted, with
``uv run pytest -m perf`` on a quiet machine. The stall and resume order is
checked without a clock, on a fake capture, in
``tests/integration/test_desktop_live_stall.py``; this uses the real capture.
"""

import asyncio
import json
import socket
import sys
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import uvicorn
from websockets.asyncio.client import connect

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.live.desktop_window import DESKTOP_WINDOW_FRAMES
from maxd.live.frames import FrameType, StreamKind, decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.waits import HANG_GUARD_SECONDS


def _screen_recording_missing() -> bool:
    if sys.platform != "darwin":
        return True
    from maxd.desktop.permissions import read_permissions

    return read_permissions().screen_recording != "granted"


pytestmark = [
    pytest.mark.perf,
    pytest.mark.mac,
    # Linux and CI runners have no Screen Recording grant; skip there instead
    # of failing, and run for real on a granted Mac session.
    pytest.mark.skipif(
        _screen_recording_missing(), reason="requires a Mac with the Screen Recording grant"
    ),
]

FRESH_FRAME_BUDGET_MS = 500


@asynccontextmanager
async def _serve(data: Path) -> AsyncGenerator[tuple[str, str]]:
    settings = Settings(data_dir=data)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("desktop perf")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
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


def test_resumed_viewer_gets_a_fresh_desktop_frame_within_budget(tmp_path: Path) -> None:
    async def measure() -> tuple[float, int]:
        async with (
            _serve(tmp_path) as (endpoint, token),
            connect(
                endpoint,
                proxy=None,
                max_queue=1,
                additional_headers={"X-Max-API": str(API_VERSION)},
            ) as websocket,
            asyncio.timeout(HANG_GUARD_SECONDS),
        ):
            await websocket.send(json.dumps({"token": token}))
            await websocket.send(json.dumps({"watch": "desktop"}))
            # No reads or ACKs, so the host fills one window and stalls.
            await asyncio.sleep(2)
            last = 0
            for _ in range(DESKTOP_WINDOW_FRAMES):
                wire = await websocket.recv()
                assert isinstance(wire, bytes)
                last = decode_frame(wire).sequence
            started = time.monotonic()
            await websocket.send(json.dumps({"desktop_ack": last}))
            wire = await websocket.recv()
            recovery_ms = 1000 * (time.monotonic() - started)
            assert isinstance(wire, bytes)
            fresh = decode_frame(wire)
            sample_age_ms = time.time_ns() // 1_000_000 - fresh.capture_timestamp_ms
            assert fresh.stream is StreamKind.DESKTOP
            assert fresh.frame_type is FrameType.H264_KEY
            assert fresh.sequence > last
            return recovery_ms, sample_age_ms

    recovery_ms, sample_age_ms = asyncio.run(measure())
    print(f"fresh desktop key {recovery_ms:.1f} ms after ACK, sample {sample_age_ms} ms old")
    assert recovery_ms < FRESH_FRAME_BUDGET_MS
    assert 0 <= sample_age_ms < FRESH_FRAME_BUDGET_MS
