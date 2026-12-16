"""Shared pages and helpers for the task 327 browser integration tests.

Split out of test_browser_verify_upload.py so each topic file stays under
the 400-line limit; the tests import these under their original names.
"""

import asyncio
import re
import struct
import threading
from collections.abc import Awaitable, Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

from playwright.async_api import Browser

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject
from maxd.approvals.types import Approval
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.policy_fixture import PolicyFixture

FORM = """<!doctype html><title>Form</title>
<input aria-label="Email">
<select aria-label="Size"><option>Small</option><option>Large</option></select>
<button onclick="out.textContent = 'Saved'; document.title = 'Done'">Save</button>
<button onclick="setTimeout(() => location.href = 'other.html', 600)">Go later</button>
<p id="out">Unsaved</p>
<div style="width: 120px; height: 60px; background: teal" role="img" aria-label="Chart"></div>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="chosen.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="chosen">nothing chosen</div>"""


OTHER = """<!doctype html><title>Other</title>
<p id="out">The other page</p>"""


TALL = """<!doctype html><title>Tall</title>
<div style="width: 120px; height: 5000px; background: teal" role="img" aria-label="Tall"></div>"""


def ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


def make_service(tmp_path: Path) -> BrowserService:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True)
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


def make_service_with_action_timeout(tmp_path: Path, action_timeout_ms: int) -> BrowserService:
    """``make_service`` with the Chromium action timeout set to ``action_timeout_ms``."""
    config = BrowserConfig(
        tmp_path / "profile",
        tmp_path / "runs",
        channel=None,
        headless=True,
        action_timeout_ms=action_timeout_ms,
    )
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


def png_size(png: bytes) -> tuple[int, int]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    return width, height


async def open_page(service: BrowserService, run: RunContext, page: Path) -> str:
    await service.session()
    return await service.view(run.run_id, str).navigate(page.as_uri())


async def wait_pending(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(5):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [approval] = pending
    return approval


class OuterSite(BaseHTTPRequestHandler):
    inner_port = 0

    def do_GET(self) -> None:
        if self.path == "/blank.html":
            body = (
                b"<!doctype html><title>Blank outer</title><iframe id=f></iframe>"
                b"<script>const d=document.getElementById('f').contentDocument;"
                b"d.body.innerHTML='<label>Attachment <input type=file multiple "
                b'onchange="chosen.textContent=[...this.files].map(f=>f.name).join()">'
                b"</label><div id=chosen>nothing chosen</div>';</script>"
            )
        else:
            body = (
                "<!doctype html><title>Outer</title>"
                f'<iframe src="http://localhost:{type(self).inner_port}/inner.html" '
                'style="width:600px;height:400px"></iframe>'
            ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


class InnerSite(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (
            b"<!doctype html><title>Inner</title>"
            b'<label>Attachment <input type="file" id="attachment" multiple '
            b'onchange="chosen.textContent = [...this.files].map((f) => '
            b"f.name + ':' + f.size).join(',')\">"
            b'</label><div id="chosen">nothing chosen</div>'
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


type CdpSend = Callable[[str, JsonObject], Awaitable[JsonObject]]


async def chrome_targets(browser: Browser) -> set[str]:
    session = await browser.new_browser_cdp_session()
    try:
        result = await cast(CdpSend, session.send)("Target.getTargets", {})
        infos = result.get("targetInfos")
        if not isinstance(infos, list):
            return set()
        targets: set[str] = set()
        for info in infos:
            if isinstance(info, dict):
                target_id = info.get("targetId")
                if isinstance(target_id, str):
                    targets.add(target_id)
        return targets
    finally:
        await session.detach()


def serve_pair() -> tuple[ThreadingHTTPServer, ThreadingHTTPServer, str]:
    inner_server = ThreadingHTTPServer(("127.0.0.1", 0), InnerSite)
    threading.Thread(target=inner_server.serve_forever, daemon=True).start()
    OuterSite.inner_port = inner_server.server_address[1]
    outer_server = ThreadingHTTPServer(("127.0.0.1", 0), OuterSite)
    threading.Thread(target=outer_server.serve_forever, daemon=True).start()
    return inner_server, outer_server, f"http://127.0.0.1:{outer_server.server_address[1]}"


async def wait_attachment(service: BrowserService, run: RunContext) -> str:
    async with asyncio.timeout(10):
        while "Attachment" not in (view := await service.view(run.run_id, str).look()):
            await asyncio.sleep(0.05)
    return view
