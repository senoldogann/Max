"""Unit tests for the three tab readers' gate path, refusal and validation.

The tools read through ``gated_read``, so each is checked for the same gate
target as ``browser_look``: the page's address, a look, and whether it was
served locally. No browser runs: the view is a stand-in.
"""

import asyncio
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser_tab import BrowserTabTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView, ViewToken

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_URL = "https://shop.example/"


class _View:
    def token(self) -> ViewToken:
        return ViewToken(0, 0)

    def changed_since(self, token: ViewToken) -> bool:
        return self.token() != token

    def __init__(self) -> None:
        self.url = _URL
        self.served_from_lan = False
        self.asked: list[tuple[str, object]] = []

    async def current_url(self) -> str:
        return self.url

    async def served_locally(self, url: str) -> bool:
        return self.served_from_lan

    async def console(self, level: str | None, limit: int) -> str:
        self.asked.append(("console", (level, limit)))
        return "console body"

    async def network(self, needle: str, limit: int) -> str:
        self.asked.append(("network", (needle, limit)))
        return "network body"

    async def network_answer(self, number: int) -> str:
        self.asked.append(("answer", number))
        return "answer body"

    async def extract(
        self, records: str, fields: dict[str, str], limit: int, approved: ApprovedRead
    ) -> str:
        self.asked.append(("extract", (records, fields, limit, approved)))
        return "records body"


class _Service:
    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self.fake_view = _View()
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
    def __init__(self, decision: GateDecision | None = None) -> None:
        self.checks: list[tuple[str, ToolTarget]] = []
        self._decision = decision or GateDecision(True)

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target))
        return self._decision

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _tools(gate: _RecordingGate) -> tuple[BrowserTabTools, _Service]:
    service = _Service()
    return BrowserTabTools(cast(BrowserService, service), gate), service


def test_each_reader_meets_the_same_gate_as_a_look() -> None:
    async def run() -> None:
        gate = _RecordingGate()
        tools, service = _tools(gate)
        assert (await tools.console(_RUN, {})).text == "console body"
        assert (await tools.network(_RUN, {"needle": "api"})).text == "network body"
        assert (await tools.network(_RUN, {"number": 3})).text == "answer body"
        assert (await tools.extract(_RUN, {"fields": {"title": "h3"}})).text == "records body"
        assert gate.checks == [
            ("browser_console", ToolTarget(_URL, "look")),
            ("browser_network", ToolTarget(_URL, "look")),
            ("browser_network", ToolTarget(_URL, "look")),
            ("browser_extract", ToolTarget(_URL, "look")),
        ]
        assert service.fake_view.asked == [
            ("console", (None, 40)),
            ("network", ("api", 20)),
            ("answer", 3),
            ("extract", ("", {"title": "h3"}, 20, ApprovedRead(_URL, False))),
        ]

    asyncio.run(run())


def test_a_local_page_is_still_reported_to_the_gate() -> None:
    async def run() -> None:
        gate = _RecordingGate()
        tools, service = _tools(gate)
        service.fake_view.served_from_lan = True
        assert not (await tools.console(_RUN, {})).is_error
        assert gate.checks[0][1].local_network is True

    asyncio.run(run())


def test_a_refused_read_is_the_gates_own_words() -> None:
    async def run() -> None:
        gate = _RecordingGate(GateDecision(False, "Max did not allow this read."))
        tools, _ = _tools(gate)
        refused = await tools.console(_RUN, {})
        assert refused.is_error
        assert refused.text == "Max did not allow this read."

    asyncio.run(run())


def test_the_engines_own_pages_are_refused_before_the_gate() -> None:
    async def run() -> None:
        gate = _RecordingGate()
        tools, service = _tools(gate)
        service.fake_view.url = "http://127.0.0.1:8770/v1/health"
        looked = await tools.console(_RUN, {})
        assert looked.is_error
        assert looked.text == "Max does not open or read its own engine's pages."
        assert gate.checks == []

    asyncio.run(run())


def test_bad_arguments_are_refused_with_the_expected_shape() -> None:
    async def run() -> None:
        tools, _ = _tools(_RecordingGate())
        assert (await tools.console(_RUN, {"level": "shout"})).is_error
        assert (await tools.console(_RUN, {"limit": 0})).is_error
        assert (await tools.network(_RUN, {"number": 1, "needle": "api"})).is_error
        assert (await tools.extract(_RUN, {"fields": {}})).is_error
        assert (await tools.extract(_RUN, {"fields": {"title": "h3"}, "limit": 51})).is_error

    asyncio.run(run())


def test_the_registry_registers_the_three_readers() -> None:
    tools, _ = _tools(_RecordingGate())
    registry = tools.registry()
    assert {spec.name for spec in registry.specs} == {
        "browser_console",
        "browser_network",
        "browser_extract",
    }
    assert all(spec.description for spec in registry.specs)
