"""Benchmark: browser live view fps and frame size over the WebSocket.

Budget from the architecture: at least 30 fps at no more than 2 Mbit/s.

Run from engine/: ``uv run python bench/live_browser.py --headless``
Without --headless it opens the bundled Chromium headed; --channel chrome
uses branded Chrome.
"""

import argparse
import asyncio
import json
import socket
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import uvicorn
from websockets.asyncio.client import connect

from maxd.api import create_app_with_browser
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.live import decode_frame
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

PAGE = """<!doctype html>
<html><head><title>Live bench</title><style>
#box { width: 160px; height: 160px; background: #3366ff;
       animation: slide 0.7s linear infinite alternate; }
@keyframes slide { from { transform: translateX(0); }
                   to { transform: translateX(900px); } }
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


@asynccontextmanager
async def live_server(browser: BrowserService, data_dir: Path) -> AsyncIterator[tuple[int, str]]:
    """Start a local maxd with a disposable device identity for the benchmarks."""
    settings = Settings(data_dir=data_dir)
    app = create_app_with_browser(settings, None, browser)
    token = DeviceTokenStore(settings.database_path).create_device_token("bench")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = cast(tuple[str, int], sock.getsockname())[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        server_task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if server_task.done():
                        server_task.result()
                        raise RuntimeError("live benchmark server stopped before it was ready")
                    await asyncio.sleep(0.02)
            yield port, token
        finally:
            server.should_exit = True
            await asyncio.wait_for(server_task, timeout=5)


async def bench(
    url: str, channel: str | None, headless: bool, seconds: float, width: int, height: int
) -> tuple[int, int, float]:
    """Return frame count, total bytes and elapsed seconds for one watch."""
    with tempfile.TemporaryDirectory() as data_dir:
        browser = BrowserService(
            BrowserConfig(
                profile_dir=Path(data_dir) / "profile",
                runs_dir=Path(data_dir) / "runs",
                channel=channel,
                headless=headless,
            ),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        async with live_server(browser, Path(data_dir)) as (port, token):
            session = await browser.session()
            await session.navigate("bench-live", url)
            frames = 0
            total_bytes = 0
            async with connect(
                f"ws://127.0.0.1:{port}/v1/live", additional_headers={"X-Max-API": "3"}
            ) as websocket:
                await websocket.send(json.dumps({"token": token}))
                await websocket.send(
                    json.dumps({"watch": "browser", "max_width": width, "max_height": height})
                )
                started = time.monotonic()
                deadline = started + seconds
                while (remaining := deadline - time.monotonic()) > 0:
                    try:
                        message = await asyncio.wait_for(websocket.recv(), timeout=remaining)
                    except TimeoutError:
                        break
                    if isinstance(message, bytes):
                        decode_frame(message)
                        frames += 1
                        total_bytes += len(message)
                elapsed = time.monotonic() - started
            return frames, total_bytes, elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default=None, help="browser channel, e.g. chrome")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--max-width", type=int, default=1280)
    parser.add_argument("--max-height", type=int, default=800)
    args = parser.parse_args()
    with serve_page() as url:
        frames, total_bytes, elapsed = asyncio.run(
            bench(url, args.channel, args.headless, args.seconds, args.max_width, args.max_height)
        )
    fps = frames / elapsed if elapsed else 0
    average = total_bytes / frames if frames else 0
    mbit_per_second = total_bytes * 8 / elapsed / 1_000_000 if elapsed else 0
    print(
        f"browser live view over {elapsed:.1f} s: {frames} frames, {fps:.1f} fps, "
        f"average frame {average:.0f} bytes, {mbit_per_second:.2f} Mbit/s"
    )
    verdict = "met" if fps >= 30 and mbit_per_second <= 2 else "not met"
    print(f"budget at least 30 fps at no more than 2 Mbit/s: {verdict}")


if __name__ == "__main__":
    main()
