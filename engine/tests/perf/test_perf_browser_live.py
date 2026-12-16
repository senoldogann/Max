"""Speed budget: 20 browser live-view frames within 2 s.

The frame headers and ordering are checked without a clock in
``tests/integration/test_live_browser.py``. Chromium's screencast slows down
with the rest of a loaded machine, so this rate holds only on a quiet one and
runs with ``uv run pytest -m perf``.
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from websockets.asyncio.client import ClientConnection, connect

from maxd.api import create_app_with_browser
from maxd.api.auth import API_VERSION
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.live import FrameType, StreamKind, decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.waits import HANG_GUARD_SECONDS

pytestmark = pytest.mark.perf

FRAME_COUNT = 20
FRAME_BUDGET_SECONDS = 2.0

PAGE = b"""<!doctype html>
<html><head><title>Live</title><style>
#box { width: 120px; height: 120px; background: #3366ff;
       animation: slide 0.5s linear infinite alternate; }
@keyframes slide { from { transform: translateX(0); }
                   to { transform: translateX(600px); } }
</style></head><body><div id="box"></div><div id="count">0</div>
<script>
let count = 0;
setInterval(() => { document.getElementById('count').textContent = String(++count); }, 16);
</script></body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _serve_page() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


@asynccontextmanager
async def _running_server(app: FastAPI) -> AsyncGenerator[int]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield port
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, HANG_GUARD_SECONDS)


async def _time_frames(websocket: ClientConnection, count: int) -> float:
    """Seconds from the first request to the ``count``-th browser frame."""
    started = time.monotonic()
    received = 0
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while received < count:
            message = await websocket.recv()
            assert isinstance(message, bytes)
            frame = decode_frame(message)
            assert frame.stream is StreamKind.BROWSER
            assert frame.frame_type is FrameType.JPEG
            received += 1
    return time.monotonic() - started


def test_browser_live_view_sends_twenty_frames_within_budget(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    browser = BrowserService(
        BrowserConfig(
            profile_dir=tmp_path / "profile",
            runs_dir=tmp_path / "runs",
            channel=None,
            headless=True,
        ),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    app = create_app_with_browser(settings, None, browser)
    token = DeviceTokenStore(settings.database_path).create_device_token("perf")

    async def run(url: str) -> float:
        try:
            async with _running_server(app) as port:
                session = await browser.session()
                await session.navigate("perf", url)
                async with connect(
                    f"ws://127.0.0.1:{port}/v1/live",
                    additional_headers={"X-Max-API": str(API_VERSION)},
                ) as websocket:
                    await websocket.send(json.dumps({"token": token}))
                    await websocket.send(
                        json.dumps({"watch": "browser", "max_width": 640, "max_height": 400})
                    )
                    return await _time_frames(websocket, FRAME_COUNT)
        finally:
            await browser.close()

    with _serve_page() as url:
        elapsed = asyncio.run(run(url))
    print(f"{FRAME_COUNT} browser live frames in {elapsed:.3f} s")
    assert elapsed <= FRAME_BUDGET_SECONDS, f"{FRAME_COUNT} frames took {elapsed:.2f} s"
