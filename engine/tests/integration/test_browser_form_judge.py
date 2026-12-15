"""Integration: the form judge flags live form submits in Chromium.

Found by the Dot completeness review (gap 11): a Turkish "Gönder"
button was already flagged by its label, but an icon-only submit in a
message form clicked through without asking.
"""

import asyncio
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.agent.gate.classifier import classify
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.targets import classifier_target
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.gates import ApprovingAskRiskyGate

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))

_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Form judge fixture</title>
<style>body { margin: 0; }</style></head><body>
<form onsubmit="event.preventDefault(); document.getElementById('out').textContent='sent!'">
  <label>Mesaj <textarea name="message"></textarea></label>
  <button style="position:absolute;left:100px;top:100px;width:120px;height:40px">Gönder</button>
</form>
<form onsubmit="event.preventDefault(); document.getElementById('out').textContent='icon!'">
  <label>Message <textarea name="message"></textarea></label>
  <button style="position:absolute;left:100px;top:200px;width:120px;height:40px"
    ><span aria-hidden="true">&#10148;</span></button>
</form>
<div id="out"></div>
</body></html>
"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = _PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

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


def test_gonder_and_icon_only_submits_are_both_flagged(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        service = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )
        gate = _ClassifyingGate()
        tools = BrowserTools(service, gate)
        try:
            await tools.navigate(_RUN, {"url": url})
            for y in (120, 220):
                step: JsonObject = {"action": "click_at", "x": 160, "y": y}
                refused = await tools.act(_RUN, {"steps": [step]})
                assert refused.is_error and "asked the owner" in refused.text
            assert [target.name for target in gate.targets] == ["Gönder", "➤"]
            latest = await tools.look(_RUN, {})
            assert "sent!" not in latest.text
            assert "icon!" not in latest.text
        finally:
            await service.close()

    with _serve() as url:
        asyncio.run(run(url))
