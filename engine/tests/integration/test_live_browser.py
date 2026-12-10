"""Integration test: CDP screencast frames over the live WebSocket."""

import asyncio
import json
import socket
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import connect

from maxd.api import create_app, create_app_with_browser
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import BrowserService
from maxd.live import BrowserLiveHub, FrameType, StreamKind, decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

PAGE = """<!doctype html>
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
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve_page() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def test_live_requires_device_token(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path), None)
    client = TestClient(app)
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/v1/live") as websocket,
    ):
        websocket.send_text(json.dumps({"token": "wrong"}))
        websocket.receive_text()
    assert caught.value.code == 4401


def test_live_rejects_a_binary_first_message(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path), None)
    client = TestClient(app)
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/v1/live") as websocket,
    ):
        websocket.send_bytes(b"\x00")
        websocket.receive_text()
    assert caught.value.code == 4401


def test_browser_screencast_frames_and_stop_on_disconnect(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    browser = BrowserService(
        BrowserConfig(profile_dir=tmp_path / "profile", channel=None, headless=True)
    )
    app = create_app_with_browser(settings, None, browser)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    hub = cast(BrowserLiveHub, app.state.live_browser)

    async def run(url: str) -> None:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = cast(tuple[str, int], sock.getsockname())[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        server_task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if time.monotonic() > deadline:
                    raise AssertionError("server did not start")
                await asyncio.sleep(0.02)
            session = await browser.session()
            await session.navigate(url)
            assert not hub.is_capturing
            sequences: list[int] = []
            async with connect(f"ws://127.0.0.1:{port}/v1/live") as websocket:
                await websocket.send(json.dumps({"token": token}))
                started = time.monotonic()
                await websocket.send(
                    json.dumps({"watch": "browser", "max_width": 640, "max_height": 400})
                )
                while len(sequences) < 20:
                    remaining = started + 2 - time.monotonic()
                    if remaining <= 0:
                        break
                    message = await asyncio.wait_for(websocket.recv(), timeout=remaining)
                    assert isinstance(message, bytes)
                    frame = decode_frame(message)
                    assert frame.stream is StreamKind.BROWSER
                    assert frame.frame_type is FrameType.JPEG
                    assert frame.payload.startswith(b"\xff\xd8")
                    assert 0 < frame.width <= 640
                    assert 0 < frame.height <= 400
                    assert frame.capture_timestamp_ms > 0
                    sequences.append(frame.sequence)
                elapsed = time.monotonic() - started
                assert len(sequences) >= 20, f"only {len(sequences)} frames in {elapsed:.2f} s"
                assert elapsed <= 2
                assert sequences == sorted(sequences)
                assert len(set(sequences)) == len(sequences)
                assert hub.is_capturing
            deadline = time.monotonic() + 2
            while hub.is_capturing and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            assert not hub.is_capturing
            assert hub.watcher_count == 0
        finally:
            server.should_exit = True
            await asyncio.wait_for(server_task, timeout=5)
            await browser.close()

    with serve_page() as url:
        asyncio.run(run(url))
