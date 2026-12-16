"""Unit tests for the browser tool descriptions, gate path, and closed-page hint."""

import asyncio
from pathlib import Path
from typing import cast

from playwright._impl._errors import TargetClosedError

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.memory import MemoryTools
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView, ViewToken
from maxd.memory import MemoryFiles
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_CLOSED = "Target page, context or browser has been closed"


class _ClosedView:
    url = "https://shop.example/"
    served_from_lan = False
    track_replay = False

    def token(self) -> ViewToken:
        return ViewToken(0, 0)

    def changed_since(self, token: ViewToken) -> bool:
        return self.token() != token

    async def current_url(self) -> str:
        return self.url

    async def served_locally(self, url: str) -> bool:
        return self.served_from_lan

    async def navigate(self, url: str) -> str:
        raise TargetClosedError(_CLOSED)

    async def look_approved(self, approved: ApprovedRead) -> str:
        raise TargetClosedError(_CLOSED)

    async def find(self, text: str, approved: ApprovedRead) -> str:
        return (
            f'<web_content nonce="n" url="https://shop.example/">\n{text}\n</web_content nonce="n">'
        )


class _Service:
    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self.fake_view = _ClosedView()
        self.engine_ports = frozenset({8770, 8771})

    def actions(self, run_id: str) -> asyncio.Lock:
        lock = self._locks.get(run_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[run_id] = lock
        return lock

    def view(self, run_id: str, redact: object) -> BrowserView:
        return cast(BrowserView, self.fake_view)

    async def session(self) -> None:
        return None


class _RecordingGate:
    def __init__(self) -> None:
        self.checks: list[tuple[str, ToolTarget]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target))
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _tools(gate: _RecordingGate | FullAutoGate) -> BrowserTools:
    return _tools_on(_Service(), gate)


def _tools_on(service: _Service, gate: _RecordingGate | FullAutoGate) -> BrowserTools:
    return BrowserTools(cast(BrowserService, service), gate)


def test_a_closed_page_tells_the_agent_to_navigate_again() -> None:
    async def run() -> None:
        tools = _tools(FullAutoGate())
        navigated = await tools.navigate(_RUN, {"url": "https://shop.example/"})
        assert navigated.is_error
        assert navigated.error_code == "target_closed"
        assert navigated.text.endswith("Call browser_navigate again; it opens a fresh page.")
        looked = await tools.look(_RUN, {})
        assert looked.is_error
        assert looked.error_code == "target_closed"
        assert looked.text.endswith("Call browser_navigate again; it opens a fresh page.")

    asyncio.run(run())


def test_find_reads_through_the_same_gate_as_look() -> None:
    async def run() -> None:
        gate = _RecordingGate()
        tools = _tools(gate)
        found = await tools.find(_RUN, {"text": "shoes"})
        assert not found.is_error
        assert "shoes" in found.text
        assert gate.checks == [("browser_find", ToolTarget("https://shop.example/", "look"))]
        refused = await tools.find(_RUN, {"text": ""})
        assert refused.is_error

    asyncio.run(run())


def test_maxd_own_pages_are_refused_before_the_gate() -> None:
    """Task 203: no policy choice or approval opens maxd's own listeners."""

    async def run() -> None:
        gate = _RecordingGate()
        service = _Service()
        tools = _tools_on(service, gate)
        for url in (
            "http://127.0.0.1:8770/v1/health",
            "http://localhost:8771/",
            "http://[::1]:8770/mcp",
            "http://2130706433:8770/",
        ):
            refused = await tools.navigate(_RUN, {"url": url})
            assert refused.is_error
            assert "own engine" in refused.text
        service.fake_view.url = "http://127.0.0.1:8770/v1/health"
        looked = await tools.look(_RUN, {})
        assert looked.is_error
        assert "own engine" in looked.text
        assert gate.checks == []

    asyncio.run(run())


def test_a_page_served_from_the_lan_reads_through_the_gate_as_local() -> None:
    """A public name that resolved to a LAN address is judged as a local page."""

    async def run() -> None:
        gate = _RecordingGate()
        service = _Service()
        service.fake_view.served_from_lan = True
        tools = _tools_on(service, gate)
        await tools.find(_RUN, {"text": "admin"})
        assert gate.checks == [
            ("browser_find", ToolTarget("https://shop.example/", "look", local_network=True))
        ]

    asyncio.run(run())


def test_the_descriptions_say_how_to_work_the_run_tab() -> None:
    specs = {spec.name: spec.description for spec in _tools(FullAutoGate()).registry().specs}
    assert "the run's tab" in specs["browser_navigate"]
    assert "single shared tab" not in " ".join(specs.values())
    assert "guessed deep URL" in specs["browser_navigate"]
    assert "9,000 characters" in specs["browser_look"]
    assert "# truncated" in specs["browser_look"]
    assert "absolute URLs" in specs["browser_find"]
    assert "one browser call at a time, never in parallel" in specs["browser_act"]
    # Task 628: "one at a time" read as one step per call; the batching
    # line and the new view in the result keep each call to many steps.
    assert "not one call per step" in specs["browser_act"]
    assert "one at a time" not in specs["browser_act"]
    assert "then look" not in specs["browser_look"]

    memory = MemoryTools(
        cast(MemoryFiles, object()), FullAutoGate(), Path("unused"), Path("unused.sqlite3")
    )
    descriptions = {spec.name: spec.description for spec in memory.registry().specs}
    assert descriptions["memory_append"].startswith("Save one lasting fact or preference")
    assert "never store secrets" in descriptions["memory_append"]
