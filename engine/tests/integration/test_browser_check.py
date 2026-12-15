"""Integration tests: browser_check against real Chromium on local fixture pages."""

import asyncio
import re
import struct
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_CHECKBOX = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<button id="go">I'm not a robot</button>
<div id="out"></div>
<script>
  document.getElementById('go').onclick = () => {
    navigator.sendBeacon('/pressed');
    document.getElementById('go').style.display = 'none';
    document.getElementById('out').textContent = 'Verified';
  };
</script>
</body></html>
"""

_WIDGET = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<iframe src="{p2}/widget-frame" style="width:320px;height:120px;border:0"></iframe>
</body></html>
"""

_WIDGET_FRAME = """<!doctype html>
<html><head><title>Widget</title></head><body>
<div id="checkbox" role="checkbox" aria-checked="false" tabindex="0"
  style="width:200px;height:60px;border:1px solid #000">I'm not a robot</div>
<script>
  const box = document.getElementById('checkbox');
  box.onclick = () => {
    navigator.sendBeacon('/pressed');
    box.setAttribute('aria-checked', 'true');
    setTimeout(() => { document.body.textContent = 'Verified'; }, 300);
  };
</script>
</body></html>
"""

_HOLD = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<button id="hold" style="width:200px;height:60px">Press &amp; Hold</button>
<div id="out"></div>
<script>
  let timer = null;
  const button = document.getElementById('hold');
  button.addEventListener('mousedown', () => {
    timer = setTimeout(() => {
      button.style.display = 'none';
      document.getElementById('out').textContent = 'Verified';
    }, 800);
  });
  button.addEventListener('mouseup', () => { clearTimeout(timer); });
</script>
</body></html>
"""

_HOLD_SLOW = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<button id="hold" style="width:200px;height:60px">Press &amp; Hold</button>
<div id="out"></div>
<script>
  // Takes the hold only once the test releases it (GET /released), so the
  // check is still running for as long as the test needs, on any machine.
  let timer = null;
  const button = document.getElementById('hold');
  const poll = async () => {
    if ((await (await fetch('/released')).text()) === 'yes') {
      button.style.display = 'none';
      document.getElementById('out').textContent = 'Verified';
    } else {
      timer = setTimeout(poll, 100);
    }
  };
  button.addEventListener('mousedown', () => { navigator.sendBeacon('/pressed'); poll(); });
  button.addEventListener('mouseup', () => { clearTimeout(timer); });
</script>
</body></html>
"""

_OPENS_GRID = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<button id="go">I'm not a robot</button>
<script>
  document.getElementById('go').onclick = () => {
    navigator.sendBeacon('/pressed');
    document.getElementById('go').style.display = 'none';
    const frame = document.createElement('iframe');
    frame.src = '/grid-frame';
    frame.style.cssText = 'width:400px;height:400px;border:0';
    document.body.appendChild(frame);
  };
</script>
</body></html>
"""

_GRID_FRAME = """<!doctype html>
<html><head><title>Challenge</title></head><body>
<div class="rc-imageselect-desc">Select all the images with a bicycle</div>
<table class="rc-imageselect-table-33"><tr><td>tile</td><td>tile</td><td>tile</td></tr></table>
<button>Verify</button>
</body></html>
"""

_GRID = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<iframe src="/grid-frame" style="width:400px;height:400px;border:0"></iframe>
</body></html>
"""

_HANG_PAGE = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<p>Nothing to see here.</p>
<iframe src="{p2}/recaptcha-hang" style="display:none"></iframe>
</body></html>
"""

_PLAIN = """<!doctype html>
<html><head><title>Fixture</title></head><body><p>Nothing to see here.</p></body></html>
"""

_BLOCKED = """<!doctype html>
<html><head><title>Blocked</title></head><body>
<h1>Sorry, you have been blocked</h1>
<p>You are unable to access this site.</p>
<p>Ray ID: 8f3a1b2c3d4e5f6a</p>
</body></html>
"""

_LOGIN = """<!doctype html>
<html><head><title>Sign in</title></head><body>
<h1>Sign in to continue</h1>
<form><input type="password" name="password"></form>
</body></html>
"""

_STUBBORN = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<button id="go">I'm not a robot</button>
<script>
  document.getElementById('go').onclick = () => { navigator.sendBeacon('/pressed'); };
</script>
</body></html>
"""


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    """The pixel size of a JPEG, read from its frame header."""
    index = 2
    while index < len(data) - 9:
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", data[index + 5 : index + 9])
            return (width, height)
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = struct.unpack(">H", data[index + 2 : index + 4])[0]
        index += 2 + length
    return None


@contextmanager
def serve_two() -> Generator[tuple[str, str, dict[str, int]]]:
    """Two origins: the page on one port, its widget frame on the other."""
    counter: dict[str, int] = {"pressed": 0, "released": 0}
    pages: dict[str, str] = {}
    ports: dict[str, int] = {}

    def make_handler() -> type[BaseHTTPRequestHandler]:
        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/recaptcha-hang":
                    time.sleep(30)
                if self.path == "/released":
                    body = b"yes" if counter["released"] else b"no"
                else:
                    body = pages.get(self.path, _PLAIN).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                if self.path == "/pressed":
                    counter["pressed"] += 1
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                self.send_response(204)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                pass

        return _Handler

    server_one = ThreadingHTTPServer(("127.0.0.1", 0), make_handler())
    server_two = ThreadingHTTPServer(("127.0.0.1", 0), make_handler())
    ports["one"] = server_one.server_address[1]
    ports["two"] = server_two.server_address[1]
    pages.update(
        {
            "/checkbox": _CHECKBOX,
            "/widget": _WIDGET.format(p2=f"http://127.0.0.1:{ports['two']}"),
            "/widget-frame": _WIDGET_FRAME,
            "/hold": _HOLD,
            "/hold-slow": _HOLD_SLOW,
            "/opens-grid": _OPENS_GRID,
            "/grid-frame": _GRID_FRAME,
            "/grid": _GRID,
            "/hang-page": _HANG_PAGE.format(p2=f"http://127.0.0.1:{ports['two']}"),
            "/plain": _PLAIN,
            "/blocked": _BLOCKED,
            "/login": _LOGIN,
            "/stubborn": _STUBBORN,
        }
    )
    threads = [
        threading.Thread(target=server.serve_forever, daemon=True)
        for server in (server_one, server_two)
    ]
    for thread in threads:
        thread.start()
    try:
        yield (
            f"http://127.0.0.1:{ports['one']}",
            f"http://127.0.0.1:{ports['two']}",
            counter,
        )
    finally:
        server_one.shutdown()
        server_two.shutdown()
        server_one.server_close()
        server_two.server_close()


class _DenyGate:
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if tool == "browser_check":
            return GateDecision(False, "No presses allowed.")
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _service(tmp_path: Path) -> BrowserService:
    return BrowserService(
        BrowserConfig(
            profile_dir=tmp_path / "profile",
            runs_dir=tmp_path / "runs",
            channel=None,
            headless=True,
        ),
        None,
        HANDOFF_KEEP_SECONDS,
    )


def test_same_origin_checkbox_passes(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/checkbox"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("passed:")
            assert "pressed the check at" in result.text
            assert result.images == ()
            assert counter["pressed"] == 1
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_cross_origin_checkbox_passes(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/widget"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("passed:")
            assert counter["pressed"] == 1
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_press_and_hold_passes(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/hold"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("passed:")
            assert "held it" in result.text
        finally:
            await service.close()

    with serve_two() as (base, _other, _counter):
        asyncio.run(run(base))


def test_a_long_check_in_one_run_does_not_hold_another_run(tmp_path: Path) -> None:
    """Task 196: a run waiting on a hold keeps only its own lock."""

    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        other = RunContext("other", "full_auto", None, "fixture-chat", ConversationTaint(False))
        try:
            assert not (await tools.navigate(_RUN, {"url": url + "/hold-slow"})).is_error
            # The longest budget, past the guard: the check keeps holding
            # until the release, however slow the navigate below is.
            checking = asyncio.create_task(tools.check(_RUN, {"timeout_s": 120}))
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not counter["pressed"]:
                    await asyncio.sleep(0.02)

            # The check cannot finish until the release below, so a shared
            # lock would hold this navigate until the guard fails the test.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                navigated = await tools.navigate(other, {"url": url + "/plain"})
            assert not navigated.is_error, navigated.text
            assert not checking.done()

            counter["released"] = 1
            passed = await asyncio.wait_for(checking, HANG_GUARD_SECONDS)
            assert not passed.is_error, passed.text
            assert passed.text.startswith("passed:")
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_grid_after_press_returns_challenge(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/opens-grid"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("challenge:")
            assert "3x3 tiles" in result.text
            assert "Verify button at box=" in result.text
            assert len(result.images) == 1
            assert result.images[0].data[:2] == b"\xff\xd8"
        finally:
            await service.close()

    with serve_two() as (base, _other, _counter):
        asyncio.run(run(base))


def test_grid_already_showing_is_unfinished_at_once(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/grid"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("unfinished:")
            assert "a picture grid is showing" in result.text
            assert len(result.images) == 1
            assert result.images[0].data[:2] == b"\xff\xd8"
            assert counter["pressed"] == 0
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_unreadable_frame_is_never_passed(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/hang-page"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("unreadable:")
        finally:
            await service.close()

    with serve_two() as (base, _other, _counter):
        asyncio.run(run(base))


def test_no_check_returns_none(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/plain"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("none:")
        finally:
            await service.close()

    with serve_two() as (base, _other, _counter):
        asyncio.run(run(base))


def test_blocked_page_is_unfinished_with_picture(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/blocked"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("unfinished:")
            assert "blocked" in result.text
            assert "The tab is left open" in result.text
            assert len(result.images) == 1
            assert result.images[0].data[:2] == b"\xff\xd8"
            assert counter["pressed"] == 0
            assert await service.view(_RUN.run_id, str).current_url() == url + "/blocked"
            # The tab left open for the owner outlives the run, bounded.
            await service.close_run(_RUN.run_id)
            assert service.has_tab(_RUN.run_id) and service.handoff_count == 1
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_login_wall_is_unfinished(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/login"})
            result = await tools.check(_RUN, {})
            assert not result.is_error
            assert result.text.startswith("unfinished:")
            assert "login wall" in result.text
            assert counter["pressed"] == 0
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_stubborn_check_is_unfinished_after_three_presses(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/stubborn"})
            result = await tools.check(_RUN, {"timeout_s": 3})
            assert not result.is_error
            assert result.text.startswith("unfinished:")
            assert "three attempts" in result.text
            assert counter["pressed"] == 3
            assert len(result.images) == 1
            assert result.images[0].data[:2] == b"\xff\xd8"
            assert await service.view(_RUN.run_id, str).current_url() == url + "/stubborn"
            # The crop is twice the check's own size.
            match = re.search(r"box=(\d+),(\d+) (\d+)x(\d+)", result.text)
            assert match is not None
            size = _jpeg_size(result.images[0].data)
            assert size is not None
            assert abs(size[0] - 2 * int(match.group(3))) <= 2
            assert abs(size[1] - 2 * int(match.group(4))) <= 2
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))


def test_gate_refusal_presses_nothing(tmp_path: Path) -> None:
    async def run(url: str, counter: dict[str, int]) -> None:
        service = _service(tmp_path)
        tools = BrowserTools(service, _DenyGate())
        try:
            await tools.navigate(_RUN, {"url": url + "/checkbox"})
            result = await tools.check(_RUN, {})
            assert result.is_error
            assert "No presses allowed." in result.text
            assert counter["pressed"] == 0
        finally:
            await service.close()

    with serve_two() as (base, _other, counter):
        asyncio.run(run(base, counter))
