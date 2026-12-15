"""Integration test: the live capture follows a popup tab the run adopts (task 219)."""

import asyncio
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from maxd.browser.driver import BrowserConfig, ChromeSession, Step
from maxd.browser.view import BrowserView
from maxd.live import BrowserLiveHub, StreamKind, decode_frame
from maxd.live import browser as live_browser
from maxd.live.browser import BrowserIdle
from support.waits import HANG_GUARD_SECONDS

#: One run id for every page this test drives.
RUN = "fixture"

OPENER_PAGE = """<!doctype html>
<html><head><title>Opener</title></head><body><h1>Opener page</h1>
<a href="popup" target="_blank" rel="noopener">Open popup</a>
<div id="count">0</div>
<script>
let count = 0;
setInterval(() => { document.getElementById('count').textContent = String(++count); }, 16);
</script></body></html>
"""

POPUP_PAGE = """<!doctype html>
<html><head><title>Popup</title></head><body><h1>Popup page</h1>
<div id="count">0</div>
<script>
let count = 0;
setInterval(() => { document.getElementById('count').textContent = String(++count); }, 16);
</script></body></html>
"""


def _frame_bytes(item: bytes | BrowserIdle) -> bytes:
    """The queued item as a frame; an idle state here fails the test."""
    assert isinstance(item, bytes), item
    return item


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (POPUP_PAGE if self.path == "/popup" else OPENER_PAGE).encode()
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


def test_live_capture_follows_an_adopted_popup_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 219: a popup the run adopts becomes its current tab, and the
    live capture moves to it instead of staying on the opener."""
    monkeypatch.setattr(live_browser, "PROBE_INTERVAL_SECONDS", 0.01)

    async def run(base: str) -> None:
        async with ChromeSession(
            BrowserConfig(
                profile_dir=tmp_path / "profile",
                runs_dir=tmp_path / "runs",
                channel=None,
                headless=True,
            )
        ) as session:
            view = BrowserView(session, RUN, str)
            opened = await view.navigate(f"{base}opener")
            hub = BrowserLiveHub(session)
            try:
                subscription = await hub.subscribe(640, 400, RUN)
                cdp = hub._cdp  # pyright: ignore[reportPrivateUsage]
                assert cdp is not None
                assert hub._captured_page is session.page_of(RUN)  # pyright: ignore[reportPrivateUsage]
                first = await asyncio.wait_for(subscription.get(), HANG_GUARD_SECONDS)
                assert decode_frame(_frame_bytes(first)).stream is StreamKind.BROWSER

                match = re.search(r'- link "Open popup" \[ref=((?:f\d+)?e\d+)\]', opened)
                assert match is not None, opened
                acted = await view.act([Step(action="click", ref=match.group(1))])
                assert "step 1 click: ok" in acted
                page = session.page_of(RUN)
                assert page is not None and page.url == f"{base}popup"

                # Capture restarts on the popup: the captured page is
                # now the adopted tab by identity, on a new CDP session,
                # and frames keep arriving.
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    while not (
                        hub._captured_page is session.page_of(RUN) and hub._cdp is not cdp  # pyright: ignore[reportPrivateUsage]
                    ):
                        await asyncio.sleep(0.01)
                    item = await subscription.get()
                    while isinstance(item, BrowserIdle):
                        item = await subscription.get()
                assert decode_frame(_frame_bytes(item)).stream is StreamKind.BROWSER
            finally:
                await hub.close()

    with serve_page() as base:
        asyncio.run(run(base))
