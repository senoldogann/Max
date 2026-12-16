"""Integration tests: Max's own pointer inside the run's page (task 608).

Bundled Chromium, headless, on a local page. The pointer's state lives in
the CDP isolated world ``CURSOR_WORLD``; page script cannot read it, so the
tests read the state through the same world and check the page's own view
from the page's main world.
"""

import asyncio
import json
import threading
import time
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

from maxd.browser.cdp import cdp_on
from maxd.browser.driver import BrowserConfig, ChromeSession, Step
from maxd.browser.driver.cursor import CURSOR_WORLD
from maxd.browser.driver.read import ApprovedRead
from maxd.json_types import JsonObject, JsonValue

RUN = "run-cursor"
#: The badge's text, as the overlay draws it.
BADGE = "Max bu sekmede \u00e7al\u0131\u015f\u0131yor"

PAGE = """<!doctype html><title>Cursor</title>
<style>
  body { margin: 0; background: #ffffff; }
  #target { position: absolute; left: 200px; top: 300px; width: 120px; height: 40px; }
  #later { position: absolute; left: 500px; top: 520px; width: 140px; height: 40px; }
  #attachment { position: absolute; left: 200px; top: 600px; }
</style>
<body>
<button id="target" onclick="out.textContent = 'clicked'">Press</button>
<button id="later" onclick="setTimeout(() => location.href = '/other', 250)">Go later</button>
<input id="attachment" type="file" aria-label="Attachment">
<p id="out">idle</p>
</body></html>"""

OTHER = """<!doctype html><title>Other</title><p id="out">the other page</p>"""

type Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (OTHER if self.path == "/other" else PAGE).encode()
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
    threading.Thread(target=server.serve_forever, daemon=True).start()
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
    import re

    match = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=((?:f\d+)?e\d+)\]', snapshot_text)
    assert match is not None, f"no {role} {name!r} in view:\n{snapshot_text}"
    return match.group(1)


async def _contexts(session: ChromeSession, run_id: str) -> list[int]:
    """The ids of the cursor world's contexts on the run's tab, newest last."""
    cdp = await session.new_cdp_session(run_id)
    try:
        seen: list[int] = []

        def collect(event: JsonObject) -> None:
            _collect(event, seen)

        cdp_on(cdp, "Runtime.executionContextCreated", collect)
        await cast(Send, cdp.send)("Runtime.enable", {})
        for _ in range(100):
            if seen:
                break
            await asyncio.sleep(0.01)
        return seen
    finally:
        await cdp.detach()


def _collect(event: JsonObject, seen: list[int]) -> None:
    context = cast(JsonObject, event.get("context") or {})
    if context.get("name") != CURSOR_WORLD:
        return
    context_id = context.get("id")
    if isinstance(context_id, int):
        seen.append(context_id)


async def _evaluate(session: ChromeSession, run_id: str, expression: str) -> JsonValue:
    """Evaluate in the cursor's isolated world: page script cannot see this."""
    cdp = await session.new_cdp_session(run_id)
    try:
        send = cast(Send, cdp.send)
        for context_id in await _contexts(session, run_id):
            answer = await send(
                "Runtime.evaluate",
                {
                    "expression": expression,
                    "contextId": context_id,
                    "returnByValue": True,
                },
            )
            result = cast(JsonObject, answer.get("result") or {})
            value = result.get("value")
            if value is not None:
                return value
        return None
    finally:
        await cdp.detach()


@dataclass(frozen=True)
class Pointer:
    """What the isolated world recorded about the overlay."""

    x: float
    y: float
    label: str
    badge: bool
    visible: bool
    clicks: int
    host: str


def _number(value: JsonValue) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else -1.0


def _text(value: JsonValue) -> str:
    return value if isinstance(value, str) else ""


def _count(value: JsonValue) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


async def pointer(session: ChromeSession, run_id: str, tries: int = 100) -> Pointer:
    for _ in range(tries):
        value = cast(JsonObject, await _evaluate(session, run_id, "globalThis.__maxCursor || null"))
        if _text(value.get("host")):
            return Pointer(
                x=_number(value.get("x")),
                y=_number(value.get("y")),
                label=_text(value.get("label")),
                badge=value.get("badge") is True,
                visible=value.get("visible") is True,
                clicks=_count(value.get("clicks")),
                host=_text(value.get("host")),
            )
        await asyncio.sleep(0.02)
    raise AssertionError("the cursor's world never reported a pointer")


async def wait_until(condition: Callable[[], Awaitable[bool]], timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if await condition():
            return True
        await asyncio.sleep(0.02)
    return False


def test_the_pointer_moves_to_the_click_point_and_rings(tmp_path: Path) -> None:
    """Task 608: a click moves the pointer to the element, then rings there."""

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            result = await session.act(
                RUN, [Step(action="click", ref=ref_for(snapshot.text, "button", "Press"))]
            )
            assert result.results[0].ok, result.results[0]
            # The pointer is decoration: the click stays well inside the step
            # budget docs/architecture/browser.md allows.
            assert result.results[0].elapsed_ms < 500, result.results[0]
            at = await pointer(session, RUN)
            assert at.visible and at.badge
            assert at.label == "click"
            assert abs(at.x - 260) <= 1 and abs(at.y - 320) <= 1
            assert at.clicks == 1

    with serve_page() as url:
        asyncio.run(run(url))


def test_the_page_cannot_read_style_or_reach_the_pointer(tmp_path: Path) -> None:
    """Task 608: closed shadow root, no hit on the page's own queries."""

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            await session.act(
                RUN, [Step(action="click", ref=ref_for(snapshot.text, "button", "Press"))]
            )
            at = await pointer(session, RUN)
            script = """() => {
              const all = [...document.querySelectorAll('*')];
              const hit = document.elementFromPoint(260, 320);
              const has = (needle) => all.filter((el) =>
                (el.textContent || '').includes(needle)).length;
              return {
                hit: hit ? hit.id : null,
                badge: has(__BADGE__),
                label: has('Max \u00b7'),
                shadows: all.filter((el) => el.shadowRoot !== null).length,
                hostPresent: all.filter((el) => el.tagName.toLowerCase() === __HOST__).length
              };
            }""".replace("__BADGE__", json.dumps(BADGE)).replace("__HOST__", json.dumps(at.host))
            seen = await session.on_page(RUN, lambda page: page.evaluate(script))
            # The page's own hit test lands on its button, not on the pointer.
            assert seen["hit"] == "target", seen
            # Nothing of the overlay's markup is in the page's DOM: all of it
            # lives in a closed shadow root. Only the empty host is there.
            assert seen["badge"] == 0 and seen["label"] == 0 and seen["shadows"] == 0, seen
            assert seen["hostPresent"] == 1, seen
            # And the accessibility tree never carries it.
            after = await session.snapshot(RUN)
            assert BADGE not in after.text
            assert "Max \u00b7" not in after.text

    with serve_page() as url:
        asyncio.run(run(url))


def test_a_model_picture_has_no_pointer_pixels(tmp_path: Path) -> None:
    """Task 608: the overlay is gone while the model's screenshot is taken."""

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            await session.act(
                RUN, [Step(action="click", ref=ref_for(snapshot.text, "button", "Press"))]
            )
            await pointer(session, RUN)
            files = session.files
            page_url = await session.current_url(RUN)
            model = await session.approved_image(
                RUN,
                ApprovedRead(page_url, True),
                lambda page: files.screenshot(page),
            )
            visible = await session.on_page(RUN, lambda page: page.screenshot(type="png"))
            await session.hide_cursor(RUN)
            clean = await session.on_page(RUN, lambda page: page.screenshot(type="png"))
            assert model != visible, "the pointer was not in the raw picture at all"
            assert model == clean, "the model's picture still carries the pointer"

    with serve_page() as url:
        asyncio.run(run(url))


def test_a_navigation_keeps_the_pointer_at_its_last_point(tmp_path: Path) -> None:
    """Task 608: a new document draws the pointer where it last was."""

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            result = await session.act(
                RUN, [Step(action="click", ref=ref_for(snapshot.text, "button", "Go later"))]
            )
            assert result.results[0].ok, result.results[0]
            assert await wait_until(lambda: _on_other_page(session), 5.0), (
                await session.current_url(RUN)
            )
            at = await pointer(session, RUN)
            assert abs(at.x - 570) <= 1 and abs(at.y - 540) <= 1
            assert at.visible and at.badge
            assert at.label == "click"

    async def _on_other_page(session: ChromeSession) -> bool:
        return (await session.current_url(RUN)).endswith("/other")

    with serve_page() as url:
        asyncio.run(run(url))


def test_reduced_motion_turns_the_sway_off(tmp_path: Path) -> None:
    """Task 608: prefers-reduced-motion stops the sway, the halo and the ring."""

    async def run(url: str, reduced: bool, profile: str) -> None:
        async with ChromeSession(config(tmp_path / profile)) as session:
            await session.navigate(RUN, url)
            cdp = None
            if reduced:
                cdp = await session.new_cdp_session(RUN)
                await cast(Send, cdp.send)(
                    "Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
                )
            snapshot = await session.snapshot(RUN)
            await session.act(
                RUN, [Step(action="click", ref=ref_for(snapshot.text, "button", "Press"))]
            )
            probe = cast(JsonObject, await _evaluate(session, RUN, "globalThis.__maxCursorProbe()"))
            assert (probe.get("reduced") is True) is reduced, probe
            assert probe.get("sway") == ("none" if reduced else "max-sway"), probe
            if cdp is not None:
                await cdp.detach()

    with serve_page() as url:
        asyncio.run(run(url, False, "profile"))
        asyncio.run(run(url, True, "profile-reduced"))


def test_the_pointer_is_gone_when_the_run_ends(tmp_path: Path) -> None:
    """Task 608: stop, run end and owner control leave no pointer or badge."""

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            snapshot = await session.snapshot(RUN)
            await session.act(
                RUN, [Step(action="click", ref=ref_for(snapshot.text, "button", "Press"))]
            )
            at = await pointer(session, RUN)
            assert at.visible
            await session.hide_cursor(RUN)
            gone = await pointer(session, RUN)
            assert not gone.visible and not gone.badge
            left = await _evaluate(
                session,
                RUN,
                f"document.documentElement.querySelector({json.dumps(at.host)}) === null",
            )
            assert left is True, left

    with serve_page() as url:
        asyncio.run(run(url))


def test_an_upload_moves_the_pointer_to_its_input(tmp_path: Path) -> None:
    """Task 608: an upload puts the pointer on the file input it fills."""

    async def run(url: str) -> None:
        async with ChromeSession(config(tmp_path / "profile")) as session:
            await session.navigate(RUN, url)
            handle = await session.on_page(RUN, lambda page: page.query_selector("#attachment"))
            assert handle is not None
            await session.move_cursor_to(RUN, handle, "upload")
            at = await pointer(session, RUN)
            assert at.visible and at.label == "upload"
            # The input's own box: its width follows the platform's fonts.
            box = await handle.bounding_box()
            assert box is not None
            middle_x = box["x"] + box["width"] / 2
            middle_y = box["y"] + box["height"] / 2
            assert abs(at.x - middle_x) <= 1 and abs(at.y - middle_y) <= 1, (at, box)

    with serve_page() as url:
        asyncio.run(run(url))
