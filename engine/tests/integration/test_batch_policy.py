"""A risky step must be sent alone only when the owner would be asked about it.

Real Chromium on a local page, the real approval gate and policy store.
"""

import asyncio
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.registry import JsonValue
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_FORM = b"""<!doctype html>
<title>Contact</title>
<form onsubmit="event.preventDefault();
  document.getElementById('out').textContent = 'Thanks ' + this.email.value;">
<input name="email" aria-label="Email">
<button>Submit</button>
</form>
<div id="out"></div>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(_FORM)))
        self.end_headers()
        self.wfile.write(_FORM)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _serve() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def _ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}" \[ref=(e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


async def _type_and_submit(tools: BrowserTools, run: RunContext, page: str) -> tuple[bool, str]:
    steps: list[JsonValue] = [
        {"action": "type", "ref": _ref(page, "textbox", "Email"), "text": "ada@example.com"},
        {"action": "click", "ref": _ref(page, "button", "Submit")},
    ]
    result = await tools.act(run, {"steps": steps})
    return result.is_error, result.text


async def _open(tools: BrowserTools, run: RunContext, url: str) -> str:
    page = await tools.navigate(run, {"url": url})
    assert not page.is_error, page.text
    return page.text


async def _open_approved(
    tools: BrowserTools, fixture: PolicyFixture, run: RunContext, url: str
) -> str:
    """Open the loopback form in Ask Risky: a local page is System settings."""
    opening = asyncio.create_task(_open(tools, run, url))
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [approval] = pending
    assert approval.category == "system_settings"
    assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
    return await opening


def test_full_auto_runs_type_and_submit_as_one_batch(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        tools = BrowserTools(service, fixture.gate)
        try:
            full_auto = fixture.run("full_auto")
            page = await _open(tools, full_auto, url)
            is_error, text = await _type_and_submit(tools, full_auto, page)
            assert not is_error, text
            look = await tools.look(full_auto, {})
            assert "Thanks ada@example.com" in look.text

            # Ask Risky would ask about the Submit, so it must come alone.
            ask_risky = fixture.run("ask_risky")
            page = await _open_approved(tools, fixture, ask_risky, url)
            is_error, text = await _type_and_submit(tools, ask_risky, page)
            assert is_error and "Send that step alone" in text

            # An explicit Ask on Send applies in Full Auto too.
            fixture.set_policy("send", "ask")
            asked = fixture.run("full_auto")
            is_error, text = await _type_and_submit(tools, asked, await _open(tools, asked, url))
            assert is_error and "Send that step alone" in text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    with _serve() as url:
        asyncio.run(run(url))
