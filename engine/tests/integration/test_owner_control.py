"""Task 227: the agent does not act while the owner holds control of a run.

The owner takes control over the real live WebSocket; the browser tools
drive a real headless Chrome and the desktop tools a scripted accessibility
driver, both wired the way maxd wires them.
"""

import asyncio
import json
import re
import socket
import threading
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import httpx
import uvicorn
from fastapi import FastAPI
from websockets.asyncio.client import ClientConnection, connect

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.owner_control import controlled_tools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.api import create_app_with_browser
from maxd.api.auth import API_VERSION
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.view import AxNode
from maxd.live.handoff import AGENT_CONTROL, Holder, holder
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
OWNER = "error [owner_has_control]"
STALE = "error [view_before_release]"
CLICK_A1: JsonObject = {"steps": [{"action": "click", "ref": "a1"}]}

PAGE = b"""<!doctype html><html><head><title>Counter</title></head><body>
<button onclick="document.getElementById('count').textContent =
  String(Number(document.getElementById('count').textContent) + 1)">Add</button>
<p>Count: <span id="count">0</span></p></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _serve_page() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


@asynccontextmanager
async def _running(app: FastAPI) -> AsyncGenerator[int]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = cast(tuple[str, int], sock.getsockname())[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while not server.started:
            assert time.monotonic() < deadline, "server did not start"
            await asyncio.sleep(0.02)
        yield port
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, HANG_GUARD_SECONDS)


class _Driver:
    """One Save button in a scripted app; records the input it receives."""

    def __init__(self) -> None:
        self.applied: list[str] = []

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return 42

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title="Save"), False)

    def focus(self, app: str) -> str:
        self.applied.append("focus")
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        self.applied.append("open")
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        return PreparedControl(
            ActionIdentity("test.editor", "AXButton", "Save", ()),
            lambda: self.applied.append(step.action),
        )


def _browser(tmp_path: Path) -> BrowserService:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True)
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


def _add_ref(view: str) -> str:
    match = re.search(r'- button "Add" \[ref=(e\d+)\]', view)
    assert match is not None, view
    return match.group(1)


def _click(ref: str) -> JsonObject:
    return {"steps": [{"action": "click", "ref": ref}]}


async def _hand(live: ClientConnection, to: Holder, run_id: str) -> None:
    await live.send(json.dumps({"control": to.value, "run_id": run_id}))
    reply = json.loads(await asyncio.wait_for(live.recv(), HANG_GUARD_SECONDS))
    assert reply == {"control": to.value, "run_id": run_id}


class _BlockingProvider:
    """A provider whose run stays live until the test releases it.

    Taking over control is refused for a run with no live task, so the
    tests that take over first start a real run on this provider.
    """

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.started.set()
        await self.release.wait()
        yield Done()


async def _start_run(port: int, token: str, provider: _BlockingProvider) -> RunContext:
    """One chat run on the live server; its context, once its task is running."""
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
        # The sandbox sets proxy variables; this is a loopback call.
        trust_env=False,
    ) as client:
        conversation = await client.post("/v1/conversations", json={})
        conversation.raise_for_status()
        conversation_id = str(conversation.json()["id"])
        run = await client.post(
            f"/v1/conversations/{conversation_id}/messages", json={"text": "test control"}
        )
        run.raise_for_status()
        run_id = str(run.json()["run_id"])
    await asyncio.wait_for(provider.started.wait(), HANG_GUARD_SECONDS)
    return RunContext(run_id, "full_auto", None, conversation_id, ConversationTaint(False))


async def _owner_holds(
    tools: ToolRegistry, driver: _Driver, ref: str, url: str, run: RunContext
) -> None:
    """Every input tool is refused, nothing reaches the page or the app; looks still work."""
    calls: tuple[tuple[str, JsonObject], ...] = (
        ("browser_act", _click(ref)),
        ("browser_navigate", {"url": url}),
        ("browser_check", {}),
        ("desktop_act", CLICK_A1),
    )
    for name, arguments in calls:
        refused = await tools.call(run, name, arguments)
        assert refused.is_error and refused.text.startswith(OWNER), (name, refused.text)
        assert "Repeat the call; do not answer, ask or finish" in refused.text
    assert driver.applied == []
    looked = await tools.call(run, "browser_look", {})
    assert not looked.is_error and "Count: 0" in looked.text


def test_owner_control_refuses_actions_until_released_and_looked_again(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        settings = Settings(data_dir=tmp_path / "data")
        browser = _browser(tmp_path)
        provider = _BlockingProvider()
        app = create_app_with_browser(settings, provider, browser)
        token = DeviceTokenStore(settings.database_path).create_device_token("phone")
        driver = _Driver()
        desktop = DesktopService(driver, time.monotonic)
        tools = controlled_tools(
            browser, desktop, FullAutoGate(), home=tmp_path, data_dir=tmp_path / "data"
        )
        try:
            async with _running(app) as port:
                active = await _start_run(port, token, provider)
                opened = await tools.call(active, "browser_navigate", {"url": url})
                assert not opened.is_error, opened.text
                before = _add_ref(opened.text)
                assert not (await tools.call(active, "desktop_look", {})).is_error
                async with connect(
                    f"ws://127.0.0.1:{port}/v1/live",
                    additional_headers={"X-Max-API": str(API_VERSION)},
                ) as live:
                    await live.send(json.dumps({"token": token}))
                    await _hand(live, Holder.OWNER, active.run_id)
                    await _owner_holds(tools, driver, before, url, active)
                    await _hand(live, Holder.AGENT, active.run_id)

                    # Views from before the release, even the look taken while
                    # the owner held control, cannot be acted on.
                    for name, arguments in (
                        ("browser_act", _click(before)),
                        ("desktop_act", CLICK_A1),
                    ):
                        stale = await tools.call(active, name, arguments)
                        assert stale.is_error and stale.text.startswith(STALE), stale.text
                    assert driver.applied == []

                    looked = await tools.call(active, "browser_look", {})
                    assert not looked.is_error, looked.text
                    acted = await tools.call(active, "browser_act", _click(_add_ref(looked.text)))
                    assert not acted.is_error, acted.text
                    assert "Count: 1" in (await tools.call(active, "browser_look", {})).text
                    assert not (await tools.call(active, "desktop_look", {})).is_error
                    assert not (await tools.call(active, "desktop_act", CLICK_A1)).is_error
                    assert driver.applied == ["click"]
                provider.release.set()
        finally:
            await desktop.close()
            await browser.close()

    with _serve_page() as url:
        asyncio.run(run(url))


def test_a_live_connection_that_ends_hands_its_runs_back(tmp_path: Path) -> None:
    async def run() -> None:
        settings = Settings(data_dir=tmp_path / "data")
        browser = _browser(tmp_path)
        provider = _BlockingProvider()
        app = create_app_with_browser(settings, provider, browser)
        token = DeviceTokenStore(settings.database_path).create_device_token("phone")
        driver = _Driver()
        desktop = DesktopService(driver, time.monotonic)
        tools = controlled_tools(
            browser, desktop, FullAutoGate(), home=tmp_path, data_dir=tmp_path / "data"
        )
        try:
            async with _running(app) as port:
                active = await _start_run(port, token, provider)
                assert not (await tools.call(active, "desktop_look", {})).is_error
                async with connect(
                    f"ws://127.0.0.1:{port}/v1/live",
                    additional_headers={"X-Max-API": str(API_VERSION)},
                ) as live:
                    await live.send(json.dumps({"token": token}))
                    await _hand(live, Holder.OWNER, active.run_id)
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    while holder(browser.owner_control.get(active.run_id)) is Holder.OWNER:
                        await asyncio.sleep(0.01)
                stale = await tools.call(active, "desktop_act", CLICK_A1)
                assert stale.text.startswith(STALE), stale.text
                assert not (await tools.call(active, "desktop_look", {})).is_error
                assert not (await tools.call(active, "desktop_act", CLICK_A1)).is_error
                assert driver.applied == ["click"]
                provider.release.set()
        finally:
            await desktop.close()
            await browser.close()

    asyncio.run(run())


def test_take_over_of_a_run_that_is_not_live_is_refused_and_stores_nothing(
    tmp_path: Path,
) -> None:
    """A finished run, or a made-up id, leaves no board entry behind.

    The host answers `agent` for the take-over, which is the truth: the
    agent still holds the run. Handing back the same unknown id is a
    no-op that answers the same way, and the board stays empty for it
    even after the connection closes.
    """

    async def run() -> None:
        settings = Settings(data_dir=tmp_path / "data")
        browser = _browser(tmp_path)
        app = create_app_with_browser(settings, None, browser)
        token = DeviceTokenStore(settings.database_path).create_device_token("phone")
        try:
            async with _running(app) as port:
                async with connect(
                    f"ws://127.0.0.1:{port}/v1/live", additional_headers={"X-Max-API": "3"}
                ) as live:
                    await live.send(json.dumps({"token": token}))
                    for to in (Holder.OWNER, Holder.AGENT):
                        await live.send(json.dumps({"control": to.value, "run_id": "no-such-run"}))
                        reply = json.loads(await asyncio.wait_for(live.recv(), HANG_GUARD_SECONDS))
                        assert reply == {"control": "agent", "run_id": "no-such-run"}
                        assert browser.owner_control.get("no-such-run") == AGENT_CONTROL
                assert browser.owner_control.get("no-such-run") == AGENT_CONTROL
        finally:
            await browser.close()

    asyncio.run(run())


class _TakeOverWhileAsking:
    """The owner takes control while the gate waits on an approval, then approves."""

    def __init__(self, browser: BrowserService) -> None:
        self._browser = browser

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if tool == "desktop_act":
            self._browser.owner_control.take_over(run.run_id, "phone")
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def test_control_taken_while_the_gate_waits_refuses_the_act(tmp_path: Path) -> None:
    async def run() -> None:
        browser = _browser(tmp_path)
        driver = _Driver()
        desktop = DesktopService(driver, time.monotonic)
        tools = controlled_tools(
            browser,
            desktop,
            _TakeOverWhileAsking(browser),
            home=tmp_path,
            data_dir=tmp_path / "data",
        )
        try:
            assert not (await tools.call(RUN, "desktop_look", {})).is_error
            refused = await tools.call(RUN, "desktop_act", CLICK_A1)
            assert refused.is_error and OWNER in refused.text, refused.text
            assert driver.applied == []
        finally:
            await desktop.close()
            await browser.close()

    asyncio.run(run())
