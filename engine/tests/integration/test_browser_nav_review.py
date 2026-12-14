"""Integration tests: the review-523-r1 findings on real Chromium (task 615).

Bundled Chromium, headless. Two names on two servers: ``pub.example`` maps
to 127.0.0.1, which this module treats as a public address, and
``router.example`` maps to ``[::1]``, the owner's network. Only the address a
page was served from says which is local, as with a public name that
resolves to a router.
"""

import asyncio
import re
import socket
import sys
import threading
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page

from maxd import local_network
from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_nav import BrowserNavigationTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver import BrowserConfig
from maxd.browser.driver.run_tabs import MAX_RUN_TABS
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("run-review", "full_auto", None, "fixture-chat")
_SECRET = "SECRET-ROUTER-ADMIN"
_POLL_S = 0.05


def _pages(router: str) -> dict[str, str]:
    return {
        "/opener": f"""<!doctype html><title>Opener</title><h1>Opener page</h1>
<script>window.open('{router}/secret');</script>""",
        "/blank": f"""<!doctype html><title>Links</title><h1>Link page</h1>
<a href="{router}/secret" target="_blank">Open the admin</a>""",
        "/flood": """<!doctype html><title>Flood</title><h1>Flood page</h1>
<script>for (let i = 0; i < 21; i++) window.open('/two?n=' + i);</script>""",
        "/hiding": """<!doctype html><title>Hiding</title>
<style>body { overflow-x: hidden; margin: 0 }</style>
<a href="/shown">Shown link</a>
<a href="/far" style="position:absolute;left:100000px;top:10px">Far right</a>
<a href="/stuck" style="position:fixed;bottom:-500px;left:10px">Fixed below</a>
<div style="height:3000px"></div>
<a href="/below">Below the fold</a>""",
        "/secret": f"<!doctype html><title>Router</title><h1>{_SECRET}</h1>",
    }


@dataclass(frozen=True, slots=True)
class _Sites:
    public: str
    router: str


def _serve(server: ThreadingHTTPServer, pages: dict[str, str]) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            body = pages.get(path, "<!doctype html><title>Two</title><p>two</p>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server.RequestHandlerClass = Handler
    threading.Thread(target=server.serve_forever, daemon=True).start()


class _IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6


@contextmanager
def _sites() -> Generator[tuple[_Sites, str]]:
    public = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    router = _IPv6Server(("::1", 0), BaseHTTPRequestHandler)
    sites = _Sites(
        f"http://pub.example:{public.server_address[1]}",
        f"http://router.example:{router.server_address[1]}",
    )
    pages = _pages(sites.router)
    _serve(public, pages)
    _serve(router, pages)
    try:
        yield sites, "MAP pub.example 127.0.0.1, MAP router.example [::1]"
    finally:
        for server in (public, router):
            server.shutdown()
            server.server_close()


@pytest.fixture(autouse=True)
def _loopback_v4_is_public(monkeypatch: pytest.MonkeyPatch) -> None:
    """127.0.0.1 stands for a public server here; ``[::1]`` stays local."""
    real = local_network.is_local_address

    def is_local_address(address: str) -> bool:
        return address != "127.0.0.1" and real(address)

    for name, module in list(sys.modules.items()):
        if name.startswith("maxd") and getattr(module, "is_local_address", None) is real:
            monkeypatch.setattr(module, "is_local_address", is_local_address)


class _RecordingGate:
    def __init__(self) -> None:
        self.checks: list[tuple[str, ToolTarget]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target))
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _Tools:
    def __init__(self, browser: BrowserService) -> None:
        self.browser = browser
        self.gate = _RecordingGate()
        self._web = BrowserTools(browser, self.gate)
        self._nav = BrowserNavigationTools(browser, self.gate)

    async def call(self, tool: str, arguments: JsonObject) -> str:
        handler = {
            "browser_navigate": self._web.navigate,
            "browser_act": self._web.act,
            "browser_look": self._web.look,
            "browser_links": self._nav.links,
            "browser_tabs": self._nav.tabs,
            "browser_wait_text": self._nav.wait_text,
        }[tool]
        return (await handler(_RUN, arguments)).text

    async def page(self) -> Page:
        page = (await self.browser.session()).page_of(_RUN.run_id)
        assert page is not None
        return page


@asynccontextmanager
async def _tools(tmp_path: Path, rules: str) -> AsyncGenerator[_Tools]:
    config = BrowserConfig(
        profile_dir=tmp_path / "profile",
        runs_dir=tmp_path / "runs",
        channel=None,
        headless=True,
        host_resolver_rules=rules,
    )
    browser = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
    try:
        yield _Tools(browser)
    finally:
        await browser.close()


async def _until_pages(page: Page, count: int) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + HANG_GUARD_SECONDS
    while len(page.context.pages) < count:
        assert loop.time() < deadline, "the page's tabs never opened"
        await asyncio.sleep(_POLL_S)


def test_a_tab_a_page_opened_to_a_local_host_is_never_read_as_public(tmp_path: Path) -> None:
    """review-523-r1 HIGH: a popup's first response arrives before Max listens, so its
    server was unknown and the tab passed as public: its title showed in the tab list
    and switching to it read the router's page without a System settings check."""

    async def run() -> None:
        with _sites() as (sites, rules):
            async with _tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/opener"})
                await _until_pages(await tools.page(), 2)
                listed = await tools.call("browser_tabs", {})
                assert f"- tab 2: (title not read: local network) -> {sites.router}/secret" in (
                    listed
                )
                assert "Router" not in listed
                await tools.call("browser_tabs", {"action": "switch", "tab": 2})
                assert tools.gate.checks[-1] == (
                    "browser_tabs",
                    ToolTarget(f"{sites.router}/secret", "look", local_network=True),
                )

    asyncio.run(run())


def test_a_tab_a_click_opened_to_a_local_host_is_withheld(tmp_path: Path) -> None:
    """review-523-r1 HIGH, the same root cause on main: the run's own click adopts a
    target=_blank tab whose server was unknown, and its page was read as public."""

    async def run() -> None:
        with _sites() as (sites, rules):
            async with _tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/blank"})
                ref = re.search(r"(e\d+)  Open the admin", await tools.call("browser_links", {}))
                assert ref is not None
                acted = await tools.call(
                    "browser_act", {"steps": [{"action": "click", "ref": ref.group(1)}]}
                )
                assert _SECRET not in acted and "Router" not in acted
                await tools.call("browser_look", {})
                assert tools.gate.checks[-1] == (
                    "browser_look",
                    ToolTarget(f"{sites.router}/secret", "look", local_network=True),
                )

    asyncio.run(run())


def test_a_page_cannot_open_more_tabs_than_the_run_limit(tmp_path: Path) -> None:
    """review-523-r1 MEDIUM: a page that opened 21 windows left the run with 22 tabs;
    the 8-tab limit held only for browser_tabs open."""

    async def run() -> None:
        with _sites() as (sites, rules):
            async with _tools(tmp_path, rules) as tools:
                opened = await tools.call("browser_navigate", {"url": f"{sites.public}/flood"})
                page = await tools.page()
                session = await tools.browser.session()
                loop = asyncio.get_running_loop()
                deadline = loop.time() + HANG_GUARD_SECONDS
                closed = ""
                while "Max closed it" not in opened + closed:
                    assert loop.time() < deadline, "no popup was closed"
                    await asyncio.sleep(_POLL_S)
                    closed += "\n".join(session.notices(_RUN.run_id))
                await _until_settled(page)
                listed = await tools.call("browser_tabs", {})
                assert f"# {MAX_RUN_TABS} tabs of this run" in listed
                assert sum(not item.is_closed() for item in page.context.pages) <= MAX_RUN_TABS

    asyncio.run(run())


async def _until_settled(page: Page) -> None:
    """Until every window the flood asked for has arrived and the extra ones are closed."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + HANG_GUARD_SECONDS
    while sum(not item.is_closed() for item in page.context.pages) > MAX_RUN_TABS:
        assert loop.time() < deadline, "the extra tabs were never closed"
        await asyncio.sleep(_POLL_S)


def test_links_leave_out_links_no_scroll_reaches(tmp_path: Path) -> None:
    """review-523-r1 MEDIUM: a link far right of a page that cannot scroll sideways, and
    one fixed below the viewport, were listed as [off view] for the model to scroll to."""

    async def run() -> None:
        with _sites() as (sites, rules):
            async with _tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/hiding"})
                listed = await tools.call("browser_links", {})
                assert "Shown link" in listed
                assert "Below the fold" in listed and "[off view]" in listed
                assert "Far right" not in listed and "Fixed below" not in listed
                assert "# 2 hidden links left out" in listed

    asyncio.run(run())


def test_wait_text_ends_when_the_tab_reaches_a_withheld_page(tmp_path: Path) -> None:
    """review-523-r1 LOW: a wait that followed the tab onto a local page it never judged
    returned at once when the text was there and only at the timeout when it was not,
    so its length said what the withheld page shows. Now it ends on arrival, unfound."""

    async def run() -> None:
        with _sites() as (sites, rules):
            async with _tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/blank"})
                page = await tools.page()
                session = await tools.browser.session()
                found: list[bool] = []
                original = cast(Callable[..., Awaitable[bool]], session.wait_text)

                async def hop_while_waiting(*args: object) -> bool:
                    waiting = asyncio.ensure_future(original(*args))
                    await asyncio.sleep(0)
                    await page.evaluate(f"location.href = '{sites.router}/secret'")
                    found.append(await waiting)
                    return found[-1]

                session.wait_text = hop_while_waiting  # type: ignore[method-assign]
                result = await tools.call("browser_wait_text", {"text": _SECRET, "timeout_s": 30})
                assert result.startswith("error [local_network]")
                assert _SECRET not in result and "the text showed" not in result
                # The text is on the router's page; the wait still did not report it.
                assert found == [False]

    asyncio.run(run())
