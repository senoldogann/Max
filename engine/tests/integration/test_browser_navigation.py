"""Integration tests: history, links, viewport, tabs and text waits on real Chromium (task 615).

Bundled Chromium, headless, on pages a server in this test serves. The tools
run as a run calls them, through a gate that allows everything and records
what it was asked, so each test also checks what the gate judged.
"""

import asyncio
import re
import threading
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_nav import BrowserNavigationTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver import BrowserConfig
from maxd.browser.driver.run_tabs import MAX_RUN_TABS
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService

_RUN = RunContext("run-nav", "full_auto", None, "fixture-chat", ConversationTaint(False))
_OTHER = RunContext("run-other", "full_auto", None, "fixture-chat", ConversationTaint(False))

_PAGES: dict[str, str] = {
    "/one": """<!doctype html><title>One</title><h1>Page one</h1>
<a href="/two">Go to two</a>
<a href="/hidden" style="display:none">Display none</a>
<a href="/skip" style="position:absolute;left:-9999px">Skip link</a>
<a href="/clip" style="position:absolute;clip:rect(0 0 0 0);width:1px;height:1px;\
overflow:hidden">Clipped</a>
<a href="/aria" aria-hidden="true">Aria hidden</a>
<a href="javascript:void(0)">Script link</a>
<div style="height:3000px"></div>
<a href="https://far.example/below">Far below</a>""",
    "/two": "<!doctype html><title>Two</title><h1>Page two</h1>",
    "/three": "<!doctype html><title>Three</title><h1>Page three</h1>",
    "/slow": """<!doctype html><title>Slow</title><h1>Waiting page</h1><div id="out"></div>
<div style="display:none">Never shown</div>
<script>setTimeout(() => { out.textContent = 'Order confirmed'; }, 300);</script>""",
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = _PAGES.get(self.path, "<!doctype html><title>Other</title><p>other</p>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _site() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


class _RecordingGate:
    """Allows everything unless told to refuse, and records what it judged."""

    def __init__(self) -> None:
        self.checks: list[tuple[str, ToolTarget]] = []
        self.refuse = False

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target))
        if self.refuse:
            return GateDecision(False, "Refused by the test gate.")
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _Tools:
    def __init__(self, browser: BrowserService, gate: _RecordingGate) -> None:
        self.browser = browser
        self.gate = gate
        self._web = BrowserTools(browser, gate)
        self._nav = BrowserNavigationTools(browser, gate)

    async def call(self, run: RunContext, tool: str, arguments: JsonObject) -> str:
        handler = {
            "browser_navigate": self._web.navigate,
            "browser_act": self._web.act,
            "browser_look": self._web.look,
            "browser_history": self._nav.history,
            "browser_links": self._nav.links,
            "browser_viewport": self._nav.viewport,
            "browser_tabs": self._nav.tabs,
            "browser_wait_text": self._nav.wait_text,
        }[tool]
        return (await handler(run, arguments)).text


@asynccontextmanager
async def _tools(tmp_path: Path) -> AsyncGenerator[_Tools]:
    config = BrowserConfig(
        profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs", channel=None, headless=True
    )
    browser = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
    try:
        yield _Tools(browser, _RecordingGate())
    finally:
        await browser.close()


# The site is served from loopback, so every look is judged as served locally.


def test_back_and_forward_open_only_the_entry_the_gate_judged(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                assert "Page one" in await tools.call(
                    _RUN, "browser_navigate", {"url": f"{site}/one"}
                )
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/two"})
                back = await tools.call(_RUN, "browser_history", {})
                assert "Page one" in back
                assert tools.gate.checks[-1] == (
                    "browser_history",
                    ToolTarget(f"{site}/one", "navigate"),
                )
                forward = await tools.call(_RUN, "browser_history", {"forward": True})
                assert "Page two" in forward
                assert tools.gate.checks[-1] == (
                    "browser_history",
                    ToolTarget(f"{site}/two", "navigate"),
                )
                # Nothing later than the newest entry, nothing to judge.
                judged = len(tools.gate.checks)
                later = await tools.call(_RUN, "browser_history", {"forward": True})
                assert later == "There is no later web page in this tab."
                assert len(tools.gate.checks) == judged

    asyncio.run(run())


def test_a_refused_back_stays_on_the_page_and_the_blank_start_is_no_page(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/one"})
                # The tab's first entry is about:blank, which no tool opens.
                assert (
                    await tools.call(_RUN, "browser_history", {})
                    == "There is no earlier web page in this tab."
                )
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/two"})
                tools.gate.refuse = True
                refused = await tools.call(_RUN, "browser_history", {})
                assert refused == "Refused by the test gate."
                tools.gate.refuse = False
                assert "Page two" in await tools.call(_RUN, "browser_look", {})

    asyncio.run(run())


def test_links_list_visible_links_marks_off_view_and_issues_their_refs(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/one"})
                listed = await tools.call(_RUN, "browser_links", {})
                assert tools.gate.checks[-1] == (
                    "browser_links",
                    ToolTarget(f"{site}/one", "look", local_network=True),
                )
                assert f"Go to two -> {site}/two\n" in listed
                assert "Far below -> https://far.example/below [off view]" in listed
                for hidden in ("Display none", "Skip link", "Clipped", "Aria hidden", "Script"):
                    assert hidden not in listed
                assert "# 3 hidden links left out" in listed
                ref = re.search(r"(e\d+)  Go to two", listed)
                assert ref is not None
                acted = await tools.call(
                    _RUN, "browser_act", {"steps": [{"action": "click", "ref": ref.group(1)}]}
                )
                assert "step 1 click: ok" in acted
                assert "Page two" in acted

    asyncio.run(run())


def test_the_viewport_takes_sane_sizes_only(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/one"})
                resized = await tools.call(_RUN, "browser_viewport", {"width": 500, "height": 400})
                assert "# viewport 500x400" in resized
                assert tools.gate.checks[-1] == (
                    "browser_viewport",
                    ToolTarget(f"{site}/one", "look", local_network=True),
                )
                judged = len(tools.gate.checks)
                too_small = await tools.call(
                    _RUN, "browser_viewport", {"width": 100, "height": 400}
                )
                assert too_small.startswith("Give browser_viewport a width")
                assert len(tools.gate.checks) == judged

    asyncio.run(run())


def test_a_run_opens_switches_and_closes_only_its_own_tabs(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/one"})
                opened = await tools.call(
                    _RUN, "browser_tabs", {"action": "open", "url": f"{site}/two"}
                )
                assert "Page two" in opened
                assert opened.endswith("# tab 2 opened; it is now the run's current tab")
                assert tools.gate.checks[-1] == (
                    "browser_tabs",
                    ToolTarget(f"{site}/two", "navigate"),
                )
                listed = await tools.call(_RUN, "browser_tabs", {})
                # Loopback is the owner's network: a title the gate never read stays unread.
                assert f"- tab 1: (title not read: local network) -> {site}/one" in listed
                assert f"- tab 2 (current): (title not read: local network) -> {site}/two" in listed
                # Another run sees none of them and cannot reach them by number.
                assert "has no tab yet" in await tools.call(_OTHER, "browser_tabs", {})
                assert (
                    await tools.call(_OTHER, "browser_tabs", {"action": "switch", "tab": 1})
                    == "This run has no tab 1; list its tabs."
                )
                await tools.call(_OTHER, "browser_navigate", {"url": f"{site}/three"})
                assert "Page three" not in await tools.call(_RUN, "browser_tabs", {})
                switched = await tools.call(_RUN, "browser_tabs", {"action": "switch", "tab": 1})
                assert "Page one" in switched
                assert tools.gate.checks[-1] == (
                    "browser_tabs",
                    ToolTarget(f"{site}/one", "look", local_network=True),
                )
                closed = await tools.call(_RUN, "browser_tabs", {"action": "close", "tab": 2})
                assert closed.startswith("Tab 2 closed.")
                assert tools.gate.checks[-1] == (
                    "browser_tabs",
                    ToolTarget(f"{site}/two", "close tab"),
                )
                listed = await tools.call(_RUN, "browser_tabs", {})
                assert "tab 2" not in listed
                assert "Page one" in await tools.call(_RUN, "browser_look", {})
                # The other run's tab is untouched.
                assert "Page three" in await tools.call(_OTHER, "browser_look", {})

    asyncio.run(run())


def test_opening_a_tab_follows_the_navigation_rules_and_the_cap(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/one"})
                judged = len(tools.gate.checks)
                for url in ("file:///etc/hosts", "http://user:pw@example.com/"):
                    refused = await tools.call(_RUN, "browser_tabs", {"action": "open", "url": url})
                    assert refused.startswith("Only HTTP and HTTPS URLs")
                assert len(tools.gate.checks) == judged
                tools.gate.refuse = True
                refused = await tools.call(
                    _RUN, "browser_tabs", {"action": "open", "url": f"{site}/two"}
                )
                assert refused == "Refused by the test gate."
                tools.gate.refuse = False
                assert "1 tabs of this run" in await tools.call(_RUN, "browser_tabs", {})
                for number in range(2, MAX_RUN_TABS + 1):
                    opened = await tools.call(
                        _RUN, "browser_tabs", {"action": "open", "url": f"{site}/{number}"}
                    )
                    assert f"# tab {number} opened" in opened
                over = await tools.call(
                    _RUN, "browser_tabs", {"action": "open", "url": f"{site}/two"}
                )
                assert over.startswith("error [browser_error]: this run already has")

    asyncio.run(run())


def test_wait_text_waits_for_visible_text_within_its_bound(tmp_path: Path) -> None:
    async def run() -> None:
        with _site() as site:
            async with _tools(tmp_path) as tools:
                await tools.call(_RUN, "browser_navigate", {"url": f"{site}/slow"})
                shown = await tools.call(_RUN, "browser_wait_text", {"text": "order confirmed"})
                assert shown.startswith("# the text showed\n")
                assert "Order confirmed" in shown
                assert tools.gate.checks[-1] == (
                    "browser_wait_text",
                    ToolTarget(f"{site}/slow", "look", local_network=True),
                )
                hidden = await tools.call(
                    _RUN, "browser_wait_text", {"text": "Never shown", "timeout_s": 1}
                )
                assert hidden.startswith("# the text did not show within 1 s\n")

    asyncio.run(run())
