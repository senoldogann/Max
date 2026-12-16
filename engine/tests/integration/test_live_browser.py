"""Integration test: CDP screencast frames over the live WebSocket."""

import asyncio
import json
import os
import signal
import socket
import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import ClientConnection, connect

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.api import create_app, create_app_with_browser
from maxd.api.auth import API_VERSION
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.live import BrowserLiveHub, FrameType, StreamKind, decode_frame
from maxd.live import browser as live_browser
from maxd.live.browser import BrowserIdle
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

#: One run id for every page these tests drive (task 138).
RUN = "fixture"


def _frame_bytes(item: bytes | BrowserIdle) -> bytes:
    """The queued item as a frame; an idle state here fails the test."""
    assert isinstance(item, bytes), item
    return item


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
        client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as websocket,
    ):
        websocket.send_text(json.dumps({"token": "wrong"}))
        websocket.receive_text()
    assert caught.value.code == 4401


def test_live_rejects_a_binary_first_message(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path), None)
    client = TestClient(app)
    with (
        pytest.raises(WebSocketDisconnect) as caught,
        client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as websocket,
    ):
        websocket.send_bytes(b"\x00")
        websocket.receive_text()
    assert caught.value.code == 4401


@asynccontextmanager
async def running_server(app: FastAPI) -> AsyncGenerator[int]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = cast(tuple[str, int], sock.getsockname())[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    server_task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while not server.started:
            if time.monotonic() > deadline:
                raise AssertionError("server did not start")
            await asyncio.sleep(0.02)
        yield port
    finally:
        server.should_exit = True
        await asyncio.wait_for(server_task, HANG_GUARD_SECONDS)


async def collect_sequences(websocket: ClientConnection, count: int) -> list[int]:
    """Receive ``count`` frames, checking each header.

    The frame rate is not asserted here: on a loaded machine Chromium's
    screencast slows down with everything else, so a rate is a speed budget
    to measure, not something a test can hold on any machine."""
    sequences: list[int] = []
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while len(sequences) < count:
            message = await websocket.recv()
            assert isinstance(message, bytes)
            frame = decode_frame(message)
            assert frame.stream is StreamKind.BROWSER
            assert frame.frame_type is FrameType.JPEG
            assert frame.payload.startswith(b"\xff\xd8")
            assert 0 < frame.width <= 640
            assert 0 < frame.height <= 400
            assert frame.capture_timestamp_ms > 0
            sequences.append(frame.sequence)
    return sequences


async def wait_capture_stopped(hub: BrowserLiveHub) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while hub.is_capturing and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
    assert not hub.is_capturing
    assert hub.watcher_count == 0


def test_browser_screencast_frames_and_stop_on_disconnect(tmp_path: Path) -> None:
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
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    hub = cast(BrowserLiveHub, app.state.live_browser)

    async def run(url: str) -> None:
        try:
            async with running_server(app) as port:
                session = await browser.session()
                await session.navigate(RUN, url)
                assert not hub.is_capturing
                async with connect(
                    f"ws://127.0.0.1:{port}/v1/live",
                    additional_headers={"X-Max-API": str(API_VERSION)},
                ) as websocket:
                    await websocket.send(json.dumps({"token": token}))
                    await websocket.send(
                        json.dumps({"watch": "browser", "max_width": 640, "max_height": 400})
                    )
                    sequences = await collect_sequences(websocket, 20)
                    assert sequences == sorted(sequences)
                    assert len(set(sequences)) == len(sequences)
                    assert hub.is_capturing
                await wait_capture_stopped(hub)
        finally:
            await browser.close()

    with serve_page() as url:
        asyncio.run(run(url))


def test_live_subscribe_failure_sends_json_error_and_closes_4500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    hub = cast(BrowserLiveHub, app.state.live_browser)

    async def cannot_start(max_width: int, max_height: int) -> None:
        raise RuntimeError("chrome cannot start")

    monkeypatch.setattr(hub, "subscribe", cannot_start)
    client = TestClient(app)
    with client.websocket_connect("/v1/live", headers={"X-Max-API": str(API_VERSION)}) as websocket:
        websocket.send_text(json.dumps({"token": token}))
        websocket.send_text(json.dumps({"watch": "browser", "max_width": 640, "max_height": 400}))
        assert json.loads(websocket.receive_text()) == {"error": "browser unavailable"}
        with pytest.raises(WebSocketDisconnect) as caught:
            websocket.receive_text()
    assert caught.value.code == 4500


def test_lifespan_closes_hub_before_browser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    hub = cast(BrowserLiveHub, app.state.live_browser)
    order: list[str] = []

    async def close_hub() -> None:
        order.append("hub")

    async def close_browser() -> None:
        order.append("browser")

    monkeypatch.setattr(hub, "close", close_hub)
    monkeypatch.setattr(browser, "close", close_browser)
    with TestClient(app):
        pass
    assert order == ["hub", "browser"]


def _test_browser(tmp_path: Path) -> BrowserService:
    return BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )


@pytest.mark.parametrize("reopen", [False, True])
def test_live_recovers_after_its_page_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reopen: bool
) -> None:
    if reopen:
        monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 60)

    async def run(url: str) -> None:
        browser = _test_browser(tmp_path)
        tools = BrowserTools(browser, FullAutoGate())
        run_context = RunContext(
            "fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)
        )
        hub = BrowserLiveHub(browser.session)
        try:
            assert not (await tools.navigate(run_context, {"url": url})).is_error
            first = await hub.subscribe(640, 400, None)
            assert (
                decode_frame(
                    _frame_bytes(await asyncio.wait_for(first.get(), HANG_GUARD_SECONDS))
                ).stream
                is StreamKind.BROWSER
            )
            session = await browser.session()
            page = session.page_of(RUN)
            assert page is not None
            await page.close()
            if reopen:
                await hub.unsubscribe(first)
                watcher = await hub.subscribe(640, 400, None)
            else:
                watcher = first
            # The original CDP handle cannot produce a frame for the new page.
            # The replacement page is blank, so the watcher is told the browser
            # is idle; frames resume once a run navigates it.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while session.page_of(RUN) is page:
                    await asyncio.sleep(0.01)
                while (await watcher.get()) != BrowserIdle(True):
                    pass
            look = await tools.look(run_context, {})
            assert not look.is_error, look.text
            assert 'url="about:blank"' in look.text
            if reopen:
                # The URL probe is off here, and it is what ends the idle state.
                return
            assert not (await tools.navigate(run_context, {"url": url})).is_error
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                item = await watcher.get()
                while isinstance(item, BrowserIdle):
                    item = await watcher.get()
                assert decode_frame(item).stream is StreamKind.BROWSER
            look = await tools.look(run_context, {})
            assert not look.is_error, look.text
            assert 'url="about:blank"' not in look.text
        finally:
            await hub.close()
            await browser.close()

    with serve_page() as url:
        asyncio.run(run(url))


def test_browser_look_relaunches_after_browser_process_dies(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = _test_browser(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        run_context = RunContext(
            "fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)
        )
        try:
            assert not (await tools.navigate(run_context, {"url": url})).is_error
            session = await service.session()
            page = session.page_of(RUN)
            assert page is not None
            browser = page.context.browser
            assert browser is not None
            cdp = await browser.new_browser_cdp_session()
            send = cast(Callable[[str], Awaitable[object]], getattr(cdp, "send"))  # noqa: B009
            reply = cast(
                dict[str, list[dict[str, int | str]]], await send("SystemInfo.getProcessInfo")
            )
            pid = next(item["id"] for item in reply["processInfo"] if item["type"] == "browser")
            assert isinstance(pid, int) and pid > 1
            disconnected = asyncio.Event()
            browser.once("disconnected", lambda _: disconnected.set())
            os.kill(pid, signal.SIGKILL)
            await asyncio.wait_for(disconnected.wait(), HANG_GUARD_SECONDS)
            look = await tools.look(run_context, {})
            assert not look.is_error, look.text
            assert 'url="about:blank"' in look.text
            assert not (await tools.navigate(run_context, {"url": url})).is_error
        finally:
            await service.close()

    with serve_page() as url:
        asyncio.run(run(url))
