"""Unit tests: the navigation tools' gate targets, refusals and wiring (task 615).

No browser runs: the view is a stand-in. Each tool that opens an address is
judged on that exact address as a navigation, before anything opens it; a
switch is a look at the tab switched to; a close is judged on its address.
"""

import asyncio
from typing import cast

import pytest

from maxd.activity.actions import action_kind
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser_nav import BrowserNavigationTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.owner_control import INPUT_TOOLS, VIEWS, tool_refusal
from maxd.approvals.presentation import approval_presentation
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.run_tabs import RunTab
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView, ViewToken
from maxd.browser.view.navigation import render_tabs
from maxd.live.handoff import RunControl
from maxd.tool_step_targets import step_kind, step_target

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_URL = "https://shop.example/"


class _View:
    def __init__(self) -> None:
        self.entry: str | None = "https://shop.example/earlier"
        self.tabs: dict[int, tuple[str, str | None]] = {2: ("https://news.example/", None)}
        self.asked: list[tuple[str, object]] = []

    def token(self) -> ViewToken:
        return ViewToken(0, 0)

    def changed_since(self, token: ViewToken) -> bool:
        return self.token() != token

    async def current_url(self) -> str:
        return _URL

    async def served_locally(self, url: str) -> bool:
        return False

    async def history_entry(self, step: int) -> str | None:
        return self.entry

    async def history(self, step: int, url: str) -> str:
        self.asked.append(("history", (step, url)))
        return "page"

    async def tab_address(self, number: int) -> tuple[str, str | None] | None:
        return self.tabs.get(number)

    async def switch_tab(self, number: int, approved: ApprovedRead) -> str:
        self.asked.append(("switch", (number, approved)))
        return "page"

    async def close_tab(self, number: int, url: str) -> str:
        self.asked.append(("close", (number, url)))
        return "closed"

    async def open_tab(self, url: str) -> str:
        self.asked.append(("open", url))
        return "page"


class _Service:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.fake_view = _View()
        self.engine_ports = frozenset({8770})

    def actions(self, run_id: str) -> asyncio.Lock:
        return self._lock

    def view(self, run_id: str, redact: object) -> BrowserView:
        return cast(BrowserView, self.fake_view)

    async def session(self) -> None:
        return None


class _Gate:
    def __init__(self) -> None:
        self.checks: list[tuple[str, ToolTarget]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checks.append((tool, target))
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _tools() -> tuple[BrowserNavigationTools, _Service, _Gate]:
    service, gate = _Service(), _Gate()
    return BrowserNavigationTools(cast(BrowserService, service), gate), service, gate


def test_back_is_judged_on_the_entry_it_opens() -> None:
    async def run() -> None:
        tools, service, gate = _tools()
        assert (await tools.history(_RUN, {})).text == "page"
        assert gate.checks == [
            ("browser_history", ToolTarget("https://shop.example/earlier", "navigate"))
        ]
        assert service.fake_view.asked == [("history", (-1, "https://shop.example/earlier"))]

    asyncio.run(run())


@pytest.mark.parametrize(
    ("entry", "text"),
    [
        (None, "There is no earlier web page in this tab."),
        ("about:blank", "There is no earlier web page in this tab."),
        ("https://user:pw@shop.example/", "There is no earlier web page in this tab."),
        ("http://127.0.0.1:8770/api", "Max does not open or read its own engine's pages."),
    ],
)
def test_back_to_what_no_tool_opens_is_refused_before_the_gate(
    entry: str | None, text: str
) -> None:
    async def run() -> None:
        tools, service, gate = _tools()
        service.fake_view.entry = entry
        result = await tools.history(_RUN, {})
        assert (result.text, result.is_error) == (text, True)
        assert gate.checks == []
        assert service.fake_view.asked == []

    asyncio.run(run())


def test_opening_a_tab_is_judged_like_browser_navigate() -> None:
    async def run() -> None:
        tools, service, gate = _tools()
        await tools.tabs(_RUN, {"action": "open", "url": "https://news.example/a"})
        assert gate.checks == [("browser_tabs", ToolTarget("https://news.example/a", "navigate"))]
        engine = await tools.tabs(_RUN, {"action": "open", "url": "http://localhost:8770/"})
        assert engine.is_error and "own engine" in engine.text
        missing = await tools.tabs(_RUN, {"action": "open"})
        assert missing.text == "Give browser_tabs the url to open."
        assert len(gate.checks) == 1
        assert service.fake_view.asked == [("open", "https://news.example/a")]

    asyncio.run(run())


def test_switching_is_a_look_at_that_tab_and_closing_is_judged_on_it() -> None:
    async def run() -> None:
        tools, service, gate = _tools()
        service.fake_view.tabs[3] = ("https://router.example/", "192.168.1.1")
        await tools.tabs(_RUN, {"action": "switch", "tab": 3})
        await tools.tabs(_RUN, {"action": "close", "tab": 2})
        assert gate.checks == [
            ("browser_tabs", ToolTarget("https://router.example/", "look", local_network=True)),
            ("browser_tabs", ToolTarget("https://news.example/", "close tab")),
        ]
        assert service.fake_view.asked == [
            ("switch", (3, ApprovedRead("https://router.example/", True))),
            ("close", (2, "https://news.example/")),
        ]
        absent = await tools.tabs(_RUN, {"action": "close", "tab": 9})
        assert absent.text == "This run has no tab 9; list its tabs."
        assert len(gate.checks) == 2

    asyncio.run(run())


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("viewport", {"width": 100, "height": 400}),
        ("viewport", {"width": 800, "height": 9000}),
        ("wait_text", {"text": ""}),
        ("wait_text", {"text": "Done", "timeout_s": 600}),
        ("links", {"limit": 0}),
        ("tabs", {"action": "steal", "tab": 1}),
        ("history", {"forward": True, "steps": 3}),
    ],
)
def test_bad_arguments_are_refused_before_the_gate(tool: str, arguments: dict[str, object]) -> None:
    async def run() -> None:
        tools, _, gate = _tools()
        result = await getattr(tools, tool)(_RUN, arguments)
        assert result.is_error
        assert gate.checks == []

    asyncio.run(run())


def _same(text: str) -> str:
    return text


def test_a_tab_on_the_owners_network_shows_no_title() -> None:
    tabs = (
        RunTab(1, "https://news.example/", "News", "93.184.216.34", False),
        RunTab(2, "https://router.example/", "Router admin", "10.0.0.1", True),
        RunTab(3, "http://192.168.1.1/", "Printer", None, False),
        RunTab(4, "about:blank", "", None, False),
    )
    text = render_tabs(tabs, _URL, "n0nce", _same)
    assert "- tab 1: News -> https://news.example/" in text
    assert "- tab 2 (current): (title not read: local network) -> https://router.example/" in text
    assert "- tab 4: (no title) -> about:blank" in text
    assert "Router admin" not in text and "Printer" not in text
    assert text.startswith('<web_content nonce="n0nce"')
    assert render_tabs((), _URL, "n0nce", _same).startswith("This run has no tab yet")


def test_the_tools_are_wired_into_owner_control_steps_and_cards() -> None:
    held = RunControl(frozenset({"phone"}), 0, 0, 0)
    for tool in ("browser_history", "browser_tabs", "browser_viewport"):
        assert tool in INPUT_TOOLS
        assert tool_refusal(held, tool) is not None
    for tool in ("browser_links", "browser_wait_text"):
        assert tool_refusal(held, tool) is None
    assert {"browser_history", "browser_links", "browser_viewport", "browser_wait_text"} <= set(
        VIEWS
    )
    # A tab list issues no view, so it never stamps one.
    assert "browser_tabs" not in VIEWS
    assert step_kind("browser_tabs", {}) == "page_read"
    assert step_kind("browser_tabs", {"action": "open"}) == "page_open"
    assert step_kind("browser_tabs", {"action": "close"}) == "page_act"
    assert step_kind("browser_history", {}) == "page_open"
    assert step_target("browser_tabs", {"action": "open", "url": "https://a.example/x"}) == (
        "a.example"
    )
    assert step_target("browser_tabs", {"action": "switch", "url": "https://a.example/"}) is None
    for tool in ("browser_history", "browser_links", "browser_tabs", "browser_wait_text"):
        assert action_kind(tool) == "browsed_web"
    opened = approval_presentation(
        "browser_history", "web_browsing", ToolTarget("https://a.example/", "navigate")
    )
    assert opened.title_key == "browser_open_site"
    switched = approval_presentation(
        "browser_tabs", "web_browsing", ToolTarget("https://a.example/", "look")
    )
    assert switched.title_key == "browser_read_site"


def test_a_web_tab_whose_server_is_unknown_shows_no_title() -> None:
    """review-523-r1 HIGH: a tab a page opened commits its first document before Max
    listens, so its server is unknown; it was listed with its title as if public."""
    text = render_tabs(
        (RunTab(1, "https://router.example/", "Router admin", None, False),), _URL, "n0nce", _same
    )
    assert "- tab 1: (title not read: local network) -> https://router.example/" in text
    assert "Router admin" not in text
