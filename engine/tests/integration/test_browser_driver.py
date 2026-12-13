"""Integration tests: the driver against real Chromium on a local page."""

import asyncio
import re
import threading
import time
from collections.abc import Awaitable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol, cast

import pytest

from maxd.browser.driver import (
    BrowserConfig,
    ChromeSession,
    NavigationTimeoutError,
    Step,
    parse_snapshot_refs,
)

#: Every driver action in these tests belongs to one run (task 138).
RUN = "run-driver"

PAGE = """<!doctype html>
<html><head><title>Fixture</title></head><body>
<label>Name <input id="name" type="text"></label>
<label>Password <input id="password" type="password"></label>
<label>Code <input id="code" type="text" autocomplete="one-time-code"></label>
<iframe src="/frame" title="Frame"></iframe>
<label>Color
  <select id="color">
    <option value="blue">Blue</option>
    <option value="red">Red</option>
  </select>
</label>
<button id="go" onclick="document.getElementById('out').textContent =
  'Hello ' + document.getElementById('name').value +
  ' pw=' + document.getElementById('password').value.length +
  ' code=' + document.getElementById('code').value.length">Go</button>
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


FRAME_PAGE = """<!doctype html>
<html><head><title>Frame</title></head><body>
<label>Frame password <input id="frame-password" type="password"></label>
<button id="check" onclick="document.getElementById('frame-out').textContent =
  'frame-pw=' + document.getElementById('frame-password').value.length">Check</button>
<div id="frame-out"></div>
</body></html>
"""


CANVAS_PAGE = """<!doctype html>
<html><head><title>Canvas</title><style>
  body { margin: 0; }
  #spacer { height: 2000px; }
  canvas { position: absolute; left: 100px; top: 1000px; }
</style></head><body>
<div id="spacer"></div>
<canvas id="pad" width="400" height="300"></canvas>
<div id="out"></div>
<script>
  const events = [];
  const pad = document.getElementById('pad');
  for (const type of ['mousedown', 'mousemove', 'mouseup']) {
    pad.addEventListener(type, (event) => {
      if (type === 'mousemove' && !(event.buttons & 1)) return;
      events.push(type + ':' + event.clientX + ',' + event.clientY);
      document.getElementById('out').textContent =
        events.join(' ') + ' dpr=' + window.devicePixelRatio;
    });
  }
</script>
</body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/slow":
            time.sleep(2)
        if self.path == "/canvas":
            body = CANVAS_PAGE
        elif self.path == "/frame":
            body = FRAME_PAGE
        else:
            body = PAGE
        body = body.encode()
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
    return BrowserConfig(
        profile_dir=profile_dir, runs_dir=profile_dir.parent / "runs", channel=None, headless=True
    )


def ref_for(snapshot_text: str, role: str, name: str) -> str:
    for ref, element in parse_snapshot_refs(snapshot_text).items():
        if element.role == role and element.name == name:
            return ref
    raise AssertionError(f"no {role} {name!r} in snapshot:\n{snapshot_text}")


def test_navigate_snapshot_and_act(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            assert await session.navigate(RUN, url) == url
            snapshot = await session.snapshot(RUN)
            assert snapshot.url == url
            assert snapshot.viewport_width == 1280
            assert snapshot.viewport_height == 800
            name_ref = ref_for(snapshot.text, "textbox", "Name")
            go_ref = ref_for(snapshot.text, "button", "Go")

            result = await session.act(
                RUN,
                [
                    Step(action="type", ref=name_ref, text="Ada"),
                    Step(action="click", ref=go_ref),
                    Step(action="wait_for", text="Hello Ada"),
                ],
            )
            assert [step.ok for step in result.results] == [True, True, True]
            assert result.settled
            assert all(step.settled for step in result.results)
            assert all(step.settle_ms <= 350 for step in result.results)

            after = await session.snapshot(RUN)
            assert "Hello Ada" in after.text

    with serve_page() as url:
        asyncio.run(run(url))


def test_long_text_paste_and_select(tmp_path: Path) -> None:
    long_text = "a name far longer than forty characters for the paste path"

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            result = await session.act(
                RUN,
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
                ],
            )
            assert [step.ok for step in result.results] == [True] * 5, result.results

    with serve_page() as url:
        asyncio.run(run(url))


def test_type_into_secret_field_is_refused(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            for name, secret in (
                ("Password", "hunter2"),
                ("Code", "123456"),
                ("Frame password", "hunter2"),
            ):
                result = await session.act(
                    RUN,
                    [
                        Step(
                            action="type",
                            ref=ref_for(snapshot.text, "textbox", name),
                            text=secret,
                        )
                    ],
                )
                assert len(result.results) == 1
                assert not result.results[0].ok
                assert result.results[0].error_code == "secret_field"
                assert result.results[0].error is not None
                assert secret not in result.results[0].error
            # A normal text field still types, and the refused fields
            # stayed empty: Go reports their lengths as zero.
            result = await session.act(
                RUN,
                [
                    Step(
                        action="type",
                        ref=ref_for(snapshot.text, "textbox", "Name"),
                        text="Ada",
                    ),
                    Step(action="click", ref=ref_for(snapshot.text, "button", "Go")),
                    Step(action="wait_for", text="Hello Ada pw=0 code=0"),
                    Step(action="click", ref=ref_for(snapshot.text, "button", "Check")),
                ],
            )
            assert [step.ok for step in result.results] == [True] * 4, result.results
            # wait_for reads the main frame only, so the frame's own
            # counter is checked in the snapshot, which includes frames.
            after = await session.snapshot(RUN)
            assert "frame-pw=0" in after.text

    with serve_page() as url:
        asyncio.run(run(url))


def test_press_into_secret_field_is_refused(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            password_ref = ref_for(snapshot.text, "textbox", "Password")
            go_ref = ref_for(snapshot.text, "button", "Go")
            # Pressing one key at a time is the same typing as a type
            # step, so it gets the same refusal, with a ref and without.
            result = await session.act(
                RUN,
                [
                    Step(action="press", ref=password_ref, key="a"),
                ],
            )
            assert len(result.results) == 1
            assert not result.results[0].ok
            assert result.results[0].error_code == "secret_field"
            # Click the field to focus it, then press with no ref: the
            # focused element is the password field, so it is refused.
            result = await session.act(
                RUN,
                [
                    Step(action="click", ref=password_ref),
                    Step(action="press", key="a"),
                ],
            )
            assert [step.ok for step in result.results] == [True, False]
            assert result.results[1].error_code == "secret_field"
            # Enter on the same field is still allowed: it produces no
            # text. Go then reports the password field stayed empty.
            result = await session.act(
                RUN,
                [
                    Step(action="press", key="Enter"),
                    Step(action="click", ref=go_ref),
                    Step(action="wait_for", text="Hello  pw=0 code=0"),
                ],
            )
            assert [step.ok for step in result.results] == [True] * 3, result.results

    with serve_page() as url:
        asyncio.run(run(url))


def test_stale_ref_and_step_limit(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            await session.snapshot(RUN)
            result = await session.act(RUN, [Step(action="click", ref="e999")])
            assert len(result.results) == 1
            assert not result.results[0].ok
            assert result.results[0].error_code == "stale_ref"

            with pytest.raises(ValueError, match="1 to 10 steps"):
                await session.act(RUN, [Step(action="press", key="Tab")] * 11)

    with serve_page() as url:
        asyncio.run(run(url))


def test_navigation_timeout(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        slow = BrowserConfig(
            profile_dir=tmp_path / "profile",
            runs_dir=tmp_path / "runs",
            channel=None,
            headless=True,
            navigation_timeout_ms=300,
        )
        async with ChromeSession(slow) as session:
            with pytest.raises(NavigationTimeoutError):
                await session.navigate(RUN, url + "slow")

    with serve_page() as url:
        asyncio.run(run(url))


def test_each_run_owns_its_own_page_and_pages_close_separately(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            assert await session.navigate("run-a", url + "a") == url + "a"
            assert await session.navigate("run-b", url) == url
            # Each run reads only the page it owns.
            assert (await session.snapshot("run-a")).url == url + "a"
            assert (await session.snapshot("run-b")).url == url
            page_b = session.page_of("run-b")
            await session.close_page("run-a")
            assert session.page_of("run-a") is None
            assert session.page_of("run-b") is page_b
            assert (await session.snapshot("run-b")).url == url
            # The closed run opens a fresh page on its next action only.
            assert (await session.snapshot("run-a")).url == "about:blank"
            assert session.page_of("run-b") is page_b
            assert session.active_run() == "run-a"

    with serve_page() as url:
        asyncio.run(run(url))


class _Emulation(Protocol):
    def send(self, method: str, params: dict[str, object]) -> Awaitable[object]: ...


def test_click_at_lands_on_the_pixel_after_scroll_and_at_dpr_2(tmp_path: Path) -> None:
    async def run(url: str, dpr: int, profile: str) -> None:
        async with ChromeSession(config(tmp_path / profile)) as session:
            await session.navigate(RUN, url + "canvas")
            cdp = None
            if dpr != 1:
                # Kept attached: detaching clears the emulation override.
                cdp = await session.new_cdp_session(RUN)
                await cast(_Emulation, cdp).send(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": 1280,
                        "height": 800,
                        "deviceScaleFactor": dpr,
                        "mobile": False,
                    },
                )
            await session.snapshot(RUN)
            result = await session.act(
                RUN,
                [
                    Step(action="scroll", scroll_y=600),
                    Step(action="click_at", x=250, y=550),
                ],
            )
            assert [step.ok for step in result.results] == [True, True], result.results
            after = await session.snapshot(RUN)
            down = re.search(r"mousedown:([\d.]+),([\d.]+)", after.text)
            assert down is not None, after.text
            assert abs(float(down.group(1)) - 250) <= 1
            assert abs(float(down.group(2)) - 550) <= 1
            assert "mouseup:250,550" in after.text
            assert f"dpr={dpr}" in after.text
            if cdp is not None:
                await cdp.detach()

    with serve_page() as url:
        asyncio.run(run(url, 1, "profile"))
        asyncio.run(run(url, 2, "profile-dpr2"))


def test_drag_at_presses_moves_and_releases(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url + "canvas")
            await session.snapshot(RUN)
            result = await session.act(
                RUN,
                [
                    Step(action="scroll", scroll_y=600),
                    Step(action="drag_at", x=150, y=450, to_x=350, to_y=650),
                ],
            )
            assert [step.ok for step in result.results] == [True, True], result.results
            after = await session.snapshot(RUN)
            assert "mousedown:150,450" in after.text
            assert "mouseup:350,650" in after.text
            moves = [
                (float(x), float(y))
                for x, y in re.findall(r"mousemove:([\d.]+),([\d.]+)", after.text)
            ]
            assert any(150 < x < 350 and 450 < y < 650 for x, y in moves), after.text

            outside = await session.act(RUN, [Step(action="click_at", x=5000, y=10)])
            assert not outside.results[0].ok
            assert outside.results[0].error_code == "target_not_actionable"

    with serve_page() as url:
        asyncio.run(run(url))
