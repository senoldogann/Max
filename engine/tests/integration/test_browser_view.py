"""Integration tests: the browser view against real Chromium on local pages."""

import asyncio
import re
import threading
from collections.abc import Awaitable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol, cast

import pytest

from maxd.action_identity import TARGET_CHANGED
from maxd.agent.gate.classifier import classify
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.targets import classifier_target
from maxd.browser.driver import BrowserConfig, ChromeSession, Step
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.browser.snapshot import VIEW_BUDGET_CHARS
from maxd.browser.view import BrowserView
from support.gates import ApprovingAskRiskyGate, FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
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


_TITLE_ONLY = """<!doctype html>
<title>Example Domain</title>
<p>This domain is for documentation examples.</p>
"""

_SEND = """<!doctype html>
<html><head><title>Send fixture</title><style>body { margin: 0; }</style></head><body>
<button style="position:absolute;left:100px;top:100px;width:120px;height:40px"
  onclick="document.getElementById('out').textContent='sent!'"><span>Send</span></button>
<div id="out"></div>
</body></html>
"""

_FRAME_SEND = """<!doctype html>
<html><head><title>Frame fixture</title><style>body { margin: 0; }</style></head><body>
<iframe title="widget" style="position:absolute;left:50px;top:50px;border:0"
  width="300" height="200"
  srcdoc="<body style='margin:0'><button style='position:absolute;left:20px;top:20px;
    width:100px;height:40px'>Send</button></body>"></iframe>
</body></html>
"""

_PAY = """<!doctype html>
<form onsubmit="event.preventDefault(); document.body.dataset.paid='yes';">
<input name="card-number" aria-label="Credit card number">
<button>Continue</button>
</form>
<p>Fixture checkout, no external connection.</p>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        pages = {
            "/second": _SECOND,
            "/title-only": _TITLE_ONLY,
            "/pay": _PAY,
            "/send": _SEND,
            "/frame-send": _FRAME_SEND,
        }
        body = pages.get(self.path, _PAGE).encode()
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
        config = BrowserConfig(
            profile_dir=tmp_path / "profile",
            runs_dir=tmp_path / "runs",
            channel=None,
            headless=True,
        )
        async with ChromeSession(config) as session:
            view = BrowserView(session, _RUN.run_id, str)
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
            # The view is the last fence; a step check (task 327) may come before it.
            diff = acted[acted.rindex("<web_content ") :]
            assert len(diff) < len(looked)

            second = await view.navigate(url + "second")
            assert "Second page" in second
            assert "# changed since" not in second
            assert "# no change since" not in second

    with serve_pages() as url:
        asyncio.run(run(url))


def test_reading_shows_visible_prose_and_does_not_invent_a_heading(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        tools = BrowserTools(service, FullAutoGate())
        try:
            page = await tools.navigate(_RUN, {"url": url + "second"})
            assert not page.is_error
            assert re.search(r'- heading "Second page" \[level=1\] \[ref=e\d+\]', page.text)
            assert "Somewhere else entirely." in page.text

            opened = await tools.navigate(_RUN, {"url": url + "title-only"})
            looked = await tools.look(_RUN, {})
            for result in (opened, looked):
                assert not result.is_error
                assert result.text.startswith("<web_content ")
                assert "# document title: Example Domain" in result.text
                assert "- heading " not in result.text
                assert "This domain is for documentation examples." in result.text
                assert result.text.splitlines()[-1].startswith("</web_content ")
        finally:
            await service.close()

    with serve_pages() as url:
        asyncio.run(run(url))


def test_a_stale_ref_returns_one_actionable_line(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        config = BrowserConfig(
            profile_dir=tmp_path / "profile",
            runs_dir=tmp_path / "runs",
            channel=None,
            headless=True,
        )
        async with ChromeSession(config) as session:
            view = BrowserView(session, _RUN.run_id, str)
            await view.navigate(url)
            acted = await view.act([Step(action="click", ref="e999")])
            lines = acted.splitlines()
            assert lines[0].startswith("step 1 click: error [stale_ref]:")
            assert "look again and use a ref from the new view" in lines[0]

    with serve_pages() as url:
        asyncio.run(run(url))


class _PageMutation(Protocol):
    def send(self, method: str, params: dict[str, str]) -> Awaitable[object]: ...


class _DuringGate(FullAutoGate):
    def __init__(self, browser: BrowserService, mode: str, url: str) -> None:
        self.browser = browser
        self.mode = mode
        self.url = url

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if tool == "browser_act":
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                if self.mode == "tool_navigation":
                    result = await BrowserTools(self.browser, FullAutoGate()).navigate(
                        _RUN, {"url": self.url + "second"}
                    )
                    assert not result.is_error
                elif self.mode == "session_restart":
                    session = await self.browser.session()
                    page = session.page_of(_RUN.run_id)
                    assert page is not None
                    await page.close()
                    # Reopen the same URL with identical controls; matching its
                    # snapshot cannot make consent for the retired page reusable.
                    await (await self.browser.session()).navigate(_RUN.run_id, self.url)
                else:
                    session = await self.browser.session()
                    cdp = await session.new_cdp_session(_RUN.run_id)
                    try:
                        await cast(_PageMutation, cdp).send(
                            "Runtime.evaluate",
                            {"expression": "document.getElementById('go').textContent = 'Pay now'"},
                        )
                    finally:
                        await cdp.detach()
        return GateDecision(True)


@pytest.mark.parametrize("during", ["tool_navigation", "live_rename", "session_restart"])
def test_a_target_changed_during_gate_does_not_click(
    tmp_path: Path,
    during: str,
) -> None:
    async def run(url: str) -> None:
        service = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        tools = BrowserTools(service, _DuringGate(service, during, url))
        try:
            original = await tools.navigate(_RUN, {"url": url})
            button = ref_in_view(original.text, "button", "Go")
            result = await tools.act(_RUN, {"steps": [{"action": "click", "ref": button}]})
            assert result.is_error and TARGET_CHANGED in result.text
            latest = await tools.look(_RUN, {})
            assert not latest.is_error
            assert "Hello " not in latest.text
            visible = {
                "tool_navigation": "Second page",
                "live_rename": "Pay now",
                "session_restart": 'button "Go"',
            }
            assert visible[during] in latest.text
        finally:
            await service.close()

    with serve_pages() as url:
        asyncio.run(run(url))


def test_live_form_fields_put_risky_browser_steps_in_their_own_call(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        tools = BrowserTools(service, ApprovingAskRiskyGate())
        try:
            page = await tools.navigate(_RUN, {"url": url + "pay"})
            button = ref_in_view(page.text, "button", "Continue")
            click: JsonObject = {"action": "click", "ref": button}
            denied = await tools.act(_RUN, {"steps": [click, {"action": "scroll"}]})
            assert denied.is_error and "Send that step alone" in denied.text
            allowed = await tools.act(_RUN, {"steps": [click]})
            assert not allowed.is_error
        finally:
            await service.close()

    with serve_pages() as url:
        asyncio.run(run(url))


class _ClassifyingGate(ApprovingAskRiskyGate):
    """Refuses exactly what the risk classifier flags, recording targets."""

    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if tool != "browser_act":
            return GateDecision(True)
        self.targets.append(target)
        if classify(classifier_target(tool, target)).risky:
            return GateDecision(False, "asked the owner")
        return GateDecision(True)


def test_a_pixel_on_a_flagged_button_is_asked_about_not_pressed(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        gate = _ClassifyingGate()
        tools = BrowserTools(service, gate)
        try:
            await tools.navigate(_RUN, {"url": url + "send"})
            # The pixel lands on the span inside the button; the gate still
            # sees the button it would press.
            refused = await tools.act(_RUN, {"steps": [{"action": "click_at", "x": 160, "y": 120}]})
            assert refused.is_error and "asked the owner" in refused.text
            assert [(t.action, t.role, t.name) for t in gate.targets] == [
                ("click_at", "button", "Send")
            ]
            latest = await tools.look(_RUN, {})
            assert "sent!" not in latest.text

            # A flagged pixel also makes the whole batch risky.
            batched = await tools.act(
                _RUN,
                {
                    "steps": [
                        {"action": "click_at", "x": 160, "y": 120},
                        {"action": "scroll", "scroll_y": 100},
                    ]
                },
            )
            assert batched.is_error and "Send that step alone" in batched.text

            # A drag that drops on the flagged button is asked about too.
            dropped = await tools.act(
                _RUN,
                {
                    "steps": [
                        {
                            "action": "drag_at",
                            "x": 600,
                            "y": 400,
                            "to_x": 160,
                            "to_y": 120,
                        }
                    ]
                },
            )
            assert dropped.is_error and "asked the owner" in dropped.text
            assert gate.targets[-1].name is not None
            assert "Send" in gate.targets[-1].name

            # An unflagged pixel presses without asking.
            allowed = await tools.act(_RUN, {"steps": [{"action": "click_at", "x": 600, "y": 400}]})
            assert not allowed.is_error, allowed.text
            assert "step 1 click_at: ok" in allowed.text

            # Frame-aware: the flagged button inside the iframe gates too.
            await tools.navigate(_RUN, {"url": url + "frame-send"})
            framed = await tools.act(_RUN, {"steps": [{"action": "click_at", "x": 120, "y": 90}]})
            assert framed.is_error and "asked the owner" in framed.text
            assert (gate.targets[-1].role, gate.targets[-1].name) == ("button", "Send")
        finally:
            await service.close()

    with serve_pages() as url:
        asyncio.run(run(url))


def test_the_tools_close_a_runs_tab_at_run_end_and_keep_the_others(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        config = BrowserConfig(
            profile_dir=tmp_path / "profile",
            runs_dir=tmp_path / "runs",
            channel=None,
            headless=True,
        )
        service = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
        tools = BrowserTools(service, FullAutoGate())
        try:
            assert not (await tools.navigate(_RUN, {"url": url})).is_error
            other = RunContext("other", "full_auto", None, "fixture-chat", ConversationTaint(False))
            assert not (await tools.navigate(other, {"url": url + "second"})).is_error
            session = await service.session()
            assert session.has_page("fixture") and session.has_page("other")

            await service.close_run("fixture")
            assert not session.has_page("fixture")
            assert session.has_page("other")

            # Only the ended run gets a new tab, on its next browser action.
            assert not (await tools.look(_RUN, {})).is_error
            assert session.has_page("fixture")
            assert session.has_page("other")
        finally:
            await service.close()

    with serve_pages() as url:
        asyncio.run(run(url))
