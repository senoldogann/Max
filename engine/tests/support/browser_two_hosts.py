"""Two names on two servers, for the run's browser tools on real Chromium (task 615).

``pub.example`` maps to 127.0.0.1, which a test treats as a public address
(``treat_v4_loopback_as_public``), and ``router.example`` maps to ``[::1]``,
the owner's network. Only the address a page was served from says which is
local, as with a public name that resolves to a router. Both servers serve
the same pages; ``/204`` answers 204 No Content and ``/dl`` an attachment,
two navigations that never commit a document.
"""

import asyncio
import socket
import sys
import threading
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.async_api import Page

from maxd import local_network
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_nav import BrowserNavigationTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.waits import HANG_GUARD_SECONDS

RUN = RunContext("run-review", "full_auto", None, "fixture-chat", ConversationTaint(False))
SECRET = "SECRET-ROUTER-ADMIN"
POLL_S = 0.05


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
        "/secret": f"<!doctype html><title>Router</title><h1>{SECRET}</h1>",
        # The test sends the popup elsewhere through ``window.w``, as the page's own script could.
        "/holder": f"""<!doctype html><title>Holder</title><h1>Holder page</h1>
<script>window.w = window.open('{router}/secret');</script>""",
        # The helper tab sends this tab elsewhere through ``opener``.
        "/hijacked": """<!doctype html><title>Hijacked</title><h1>Hijacked page</h1>
<script>window.open('/helper');</script>""",
        "/helper": f"""<!doctype html><title>Helper</title><h1>Helper page</h1>
<script>opener.location = '{router}/secret';</script>""",
        "/app": """<!doctype html><title>App</title>
<style>html,body{height:100%;margin:0;overflow:hidden} main{height:100%;overflow:auto}</style>
<main><a href="/top">Top link</a><div style="height:3000px"></div>
<a href="/inbox-item">Inner scroller link</a></main>""",
        "/first": "<!doctype html><title>First</title><h1>First page</h1>",
        "/second": "<!doctype html><title>Second</title><h1>Second page</h1>",
    }


@dataclass(frozen=True, slots=True)
class Sites:
    public: str
    router: str


def _answer(handler: BaseHTTPRequestHandler, pages: dict[str, str]) -> None:
    path = handler.path.split("?", 1)[0]
    if path == "/204":
        handler.send_response(204)
        handler.end_headers()
        return
    if path == "/dl":
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.send_header("Content-Disposition", "attachment; filename=x.bin")
        handler.send_header("Content-Length", "3")
        handler.end_headers()
        handler.wfile.write(b"abc")
        return
    body = pages.get(path, "<!doctype html><title>Two</title><p>two</p>").encode()
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _serve(server: ThreadingHTTPServer, pages: dict[str, str]) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            _answer(self, pages)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server.RequestHandlerClass = Handler
    threading.Thread(target=server.serve_forever, daemon=True).start()


class _IPv6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6


@contextmanager
def two_sites() -> Generator[tuple[Sites, str]]:
    """Both servers, and the host resolver rules that send each name to its server."""
    public = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    router = _IPv6Server(("::1", 0), BaseHTTPRequestHandler)
    sites = Sites(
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


def treat_v4_loopback_as_public(monkeypatch: pytest.MonkeyPatch) -> None:
    """127.0.0.1 stands for a public server; ``[::1]`` stays local."""
    real = local_network.is_local_address

    def is_local_address(address: str) -> bool:
        return address != "127.0.0.1" and real(address)

    for name, module in list(sys.modules.items()):
        if name.startswith("maxd") and getattr(module, "is_local_address", None) is real:
            monkeypatch.setattr(module, "is_local_address", is_local_address)


class RecordingGate:
    def __init__(self) -> None:
        self.checks: list[tuple[str, ToolTarget]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target))
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class Tools:
    def __init__(self, browser: BrowserService) -> None:
        self.browser = browser
        self.gate = RecordingGate()
        self._web = BrowserTools(browser, self.gate)
        self._nav = BrowserNavigationTools(browser, self.gate)

    async def call(self, tool: str, arguments: JsonObject) -> str:
        handler = {
            "browser_navigate": self._web.navigate,
            "browser_act": self._web.act,
            "browser_look": self._web.look,
            "browser_history": self._nav.history,
            "browser_links": self._nav.links,
            "browser_tabs": self._nav.tabs,
            "browser_wait_text": self._nav.wait_text,
        }[tool]
        return (await handler(RUN, arguments)).text

    async def page(self) -> Page:
        page = (await self.browser.session()).page_of(RUN.run_id)
        assert page is not None
        return page


@asynccontextmanager
async def browser_tools(tmp_path: Path, rules: str) -> AsyncGenerator[Tools]:
    config = BrowserConfig(
        profile_dir=tmp_path / "profile",
        runs_dir=tmp_path / "runs",
        channel=None,
        headless=True,
        host_resolver_rules=rules,
    )
    browser = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
    try:
        yield Tools(browser)
    finally:
        await browser.close()


async def until(condition: Callable[[], bool], what: str) -> None:
    """Poll ``condition`` until it holds, failing after the hang guard."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + HANG_GUARD_SECONDS
    while not condition():
        assert loop.time() < deadline, f"{what} never happened"
        await asyncio.sleep(POLL_S)


async def until_pages(page: Page, count: int) -> None:
    await until(lambda: len(page.context.pages) >= count, "the page's tabs opening")
