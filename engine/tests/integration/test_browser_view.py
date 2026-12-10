"""Integration tests: the browser view against real Chromium on local pages."""

import asyncio
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.browser.driver import BrowserConfig, ChromeSession, Step
from maxd.browser.snapshot import VIEW_BUDGET_CHARS
from maxd.browser.view import BrowserView

# The driver integration test's fixture page, plus a second page to navigate to.
_PAGE = """<!doctype html>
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

_SECOND = """<!doctype html>
<html><head><title>Second</title></head><body>
<h1>Second page</h1>
<p>Somewhere else entirely.</p>
</body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (_SECOND if self.path == "/second" else _PAGE).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve_pages() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def ref_in_view(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}" \[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


def test_look_act_diff_and_navigate_to_a_second_page(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        config = BrowserConfig(profile_dir=tmp_path / "profile", channel=None, headless=True)
        async with ChromeSession(config) as session:
            view = BrowserView(session)
            full = await view.navigate(url)
            assert len(full) <= VIEW_BUDGET_CHARS
            assert full.startswith("<web_content ")
            name_ref = ref_in_view(full, "textbox", "Name")
            go_ref = ref_in_view(full, "button", "Go")

            looked = await view.look()
            assert len(looked) <= VIEW_BUDGET_CHARS
            assert ref_in_view(looked, "button", "Go") == go_ref

            acted = await view.act(
                [
                    Step(action="type", ref=name_ref, text="Ada"),
                    Step(action="click", ref=go_ref),
                    Step(action="wait_for", text="Hello Ada"),
                ]
            )
            assert "step 1 type: ok" in acted
            assert "step 2 click: ok" in acted
            assert "step 3 wait_for: ok" in acted
            assert "# changed since the last observation" in acted
            assert "Hello Ada" in acted
            diff = acted[acted.index("<web_content ") :]
            assert len(diff) < len(looked)

            second = await view.navigate(url + "second")
            assert "Second page" in second
            assert "# changed since" not in second
            assert "# no change since" not in second

    with serve_pages() as url:
        asyncio.run(run(url))


def test_a_stale_ref_returns_one_actionable_line(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        config = BrowserConfig(profile_dir=tmp_path / "profile", channel=None, headless=True)
        async with ChromeSession(config) as session:
            view = BrowserView(session)
            await view.navigate(url)
            acted = await view.act([Step(action="click", ref="e999")])
            lines = acted.splitlines()
            assert lines[0].startswith("step 1 click: error [stale_ref]:")
            assert "look again and use a ref from the new view" in lines[0]

    with serve_pages() as url:
        asyncio.run(run(url))
