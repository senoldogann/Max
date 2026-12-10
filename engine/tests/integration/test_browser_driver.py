"""Integration tests: the driver against real Chromium on a local page."""

import asyncio
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from maxd.browser.driver import (
    BrowserConfig,
    ChromeSession,
    NavigationTimeoutError,
    Step,
    parse_snapshot_refs,
)

PAGE = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<label>Name <input id="name" type="text"></label>
<label>Color
  <select id="color">
    <option value="blue">Blue</option>
    <option value="red">Red</option>
  </select>
</label>
<button id="go" onclick="document.getElementById('out').textContent =
  'Hello ' + document.getElementById('name').value">Go</button>
<div id="out"></div>
<div id="picked"></div>
<script>
  document.getElementById('color').addEventListener('change', (event) => {
    document.getElementById('picked').textContent =
      'Color: ' + event.target.selectedOptions[0].label;
  });
</script>
</body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/slow":
            time.sleep(2)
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


def config(profile_dir: Path) -> BrowserConfig:
    return BrowserConfig(profile_dir=profile_dir, channel=None, headless=True)


def ref_for(snapshot_text: str, role: str, name: str) -> str:
    for ref, element in parse_snapshot_refs(snapshot_text).items():
        if element.role == role and element.name == name:
            return ref
    raise AssertionError(f"no {role} {name!r} in snapshot:\n{snapshot_text}")


def test_navigate_snapshot_and_act(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            assert await session.navigate(url) == url
            snapshot = await session.snapshot()
            assert snapshot.url == url
            assert snapshot.viewport_width == 1280
            assert snapshot.viewport_height == 800
            name_ref = ref_for(snapshot.text, "textbox", "Name")
            go_ref = ref_for(snapshot.text, "button", "Go")

            result = await session.act(
                [
                    Step(action="type", ref=name_ref, text="Ada"),
                    Step(action="click", ref=go_ref),
                    Step(action="wait_for", text="Hello Ada"),
                ]
            )
            assert [step.ok for step in result.results] == [True, True, True]
            assert result.settled
            assert all(step.settled for step in result.results)
            assert all(step.settle_ms <= 350 for step in result.results)

            after = await session.snapshot()
            assert "Hello Ada" in after.text

    with serve_page() as url:
        asyncio.run(run(url))


def test_long_text_paste_and_select(tmp_path: Path) -> None:
    long_text = "a name far longer than forty characters for the paste path"

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(url)
            snapshot = await session.snapshot()
            result = await session.act(
                [
                    Step(
                        action="type",
                        ref=ref_for(snapshot.text, "textbox", "Name"),
                        text=long_text,
                    ),
                    Step(
                        action="select",
                        ref=ref_for(snapshot.text, "combobox", "Color"),
                        option="Red",
                    ),
                    Step(action="click", ref=ref_for(snapshot.text, "button", "Go")),
                    Step(action="wait_for", text=f"Hello {long_text}"),
                    Step(action="wait_for", text="Color: Red"),
                ]
            )
            assert [step.ok for step in result.results] == [True] * 5, result.results

    with serve_page() as url:
        asyncio.run(run(url))


def test_stale_ref_and_step_limit(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(url)
            await session.snapshot()
            result = await session.act([Step(action="click", ref="e999")])
            assert len(result.results) == 1
            assert not result.results[0].ok
            assert result.results[0].error_code == "stale_ref"

            with pytest.raises(ValueError, match="1 to 10 steps"):
                await session.act([Step(action="press", key="Tab")] * 11)

    with serve_page() as url:
        asyncio.run(run(url))


def test_navigation_timeout(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        slow = BrowserConfig(
            profile_dir=tmp_path / "profile",
            channel=None,
            headless=True,
            navigation_timeout_ms=300,
        )
        async with ChromeSession(slow) as session:
            with pytest.raises(NavigationTimeoutError):
                await session.navigate(url + "slow")

    with serve_page() as url:
        asyncio.run(run(url))
