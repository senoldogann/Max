"""Unit tests for the browser tool descriptions, gate path, and closed-page hint."""

import asyncio
from pathlib import Path
from typing import cast

from playwright.async_api import Error as PlaywrightError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.memory import MemoryTools
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView
from maxd.memory import MemoryFiles
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None)
_CLOSED = "Target page, context or browser has been closed"


class _ClosedView:
    epoch = 0

    async def current_url(self) -> str:
        return "https://shop.example/"

    async def navigate(self, url: str) -> str:
        raise PlaywrightError(_CLOSED)

    async def look(self) -> str:
        raise PlaywrightError(_CLOSED)

    async def find(self, text: str) -> str:
        return (
            f'<web_content nonce="n" url="https://shop.example/">\n{text}\n</web_content nonce="n">'
        )


class _Service:
    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._view = _ClosedView()

    def actions(self, run_id: str) -> asyncio.Lock:
        lock = self._locks.get(run_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[run_id] = lock
        return lock

    def view(self, run_id: str) -> BrowserView:
        return cast(BrowserView, self._view)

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
    return BrowserTools(cast(BrowserService, _Service()), gate)


def test_a_closed_page_tells_the_agent_to_navigate_again() -> None:
    async def run() -> None:
        tools = _tools(FullAutoGate())
        navigated = await tools.navigate(_RUN, {"url": "https://shop.example/"})
        assert navigated.is_error
        assert navigated.text.endswith("Call browser_navigate again; it opens a fresh page.")
        looked = await tools.look(_RUN, {})
        assert looked.is_error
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


def test_the_descriptions_say_how_to_work_the_run_tab() -> None:
    specs = {spec.name: spec.description for spec in _tools(FullAutoGate()).registry().specs}
    assert "the run's tab" in specs["browser_navigate"]
    assert "single shared tab" not in " ".join(specs.values())
    assert "guessed deep URL" in specs["browser_navigate"]
    assert "9,000 characters" in specs["browser_look"]
    assert "# truncated" in specs["browser_look"]
    assert "absolute URLs" in specs["browser_find"]
    assert "one at a time" in specs["browser_act"]

    memory = MemoryTools(cast(MemoryFiles, object()), FullAutoGate(), Path("unused"))
    descriptions = {spec.name: spec.description for spec in memory.registry().specs}
    assert descriptions["memory_append"].startswith("Save one lasting fact or preference")
    assert "never store secrets" in descriptions["memory_append"]
