"""After a card fill, desktop reads of a browser app are refused (task 311).

The filled card may be visible in the browser window, and a desktop
look's screenshot is not masked, so look and search on a browser app
are refused for the rest of the run. Other apps stay readable, and a
browser stays readable until a card is filled.
"""

import asyncio
from time import monotonic

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.service import DesktopService
from maxd.json_types import JsonObject
from support.gates import FullAutoGate
from unit.test_desktop_look import DenseDriver


def _run() -> RunContext:
    return RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _look(front: str, *, card_filled: bool) -> tuple[bool, str]:
    async def scenario() -> tuple[bool, str]:
        driver = DenseDriver()
        driver.front = front
        service = DesktopService(driver, monotonic)
        try:
            run = _run()
            if card_filled:
                run.activity.add_card_filled_host("shop.example")
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            result = await tools.call(run, "desktop_look", {})
            return result.is_error, result.text
        finally:
            await service.close()

    return asyncio.run(scenario())


def test_a_browser_look_is_refused_after_a_card_fill() -> None:
    is_error, text = _look("com.google.Chrome", card_filled=True)
    assert is_error
    assert "card was filled" in text


def test_a_browser_look_is_allowed_before_any_card_fill() -> None:
    is_error, _text = _look("com.google.Chrome", card_filled=False)
    assert not is_error


def test_another_app_stays_readable_after_a_card_fill() -> None:
    is_error, _text = _look("test.editor", card_filled=True)
    assert not is_error


_SEARCH: JsonObject = {"app": "com.google.Chrome", "query": "Inbox"}


class _FillDuringGate:
    """A gate whose wait lets a card fill land, as an owner approval can."""

    def __init__(self, run: RunContext) -> None:
        self._run = run

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self._run.activity.add_card_filled_host("shop.example")
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _call(tool: str, arguments: JsonObject, *, fill_during_gate: bool) -> tuple[bool, str]:
    """Run one browser-front desktop tool; the card is filled before the call
    or while the gate waits."""

    async def scenario() -> tuple[bool, str]:
        driver = DenseDriver()
        driver.front = "com.google.Chrome"
        service = DesktopService(driver, monotonic)
        try:
            run = _run()
            if fill_during_gate:
                gate: FullAutoGate | _FillDuringGate = _FillDuringGate(run)
            else:
                run.activity.add_card_filled_host("shop.example")
                gate = FullAutoGate()
            tools = DesktopTools(service, gate, None).registry()
            result = await tools.call(run, tool, arguments)
            return result.is_error, result.text
        finally:
            await service.close()

    return asyncio.run(scenario())


def test_a_look_is_refused_when_the_card_is_filled_while_the_gate_waits() -> None:
    """Found in PR #1004's security review: a fill that lands during the gate
    wait slipped past the check made before it."""
    is_error, text = _call("desktop_look", {}, fill_during_gate=True)
    assert is_error
    assert "card was filled" in text


def test_a_search_is_refused_when_the_card_is_filled_while_the_gate_waits() -> None:
    """Found in PR #1004's security review: the search shares the look's race."""
    is_error, text = _call("desktop_search", _SEARCH, fill_during_gate=True)
    assert is_error
    assert "card was filled" in text


def test_a_browser_search_is_refused_after_a_card_fill() -> None:
    """Found in PR #1004's security review: the search path had no test."""
    is_error, text = _call("desktop_search", _SEARCH, fill_during_gate=False)
    assert is_error
    assert "card was filled" in text


def test_a_batch_ending_on_a_browser_is_refused_after_a_card_fill() -> None:
    """Found in PR #1004's security review: the read ending a desktop_act
    batch had no test."""
    is_error, text = _call(
        "desktop_act",
        {"steps": [{"action": "open", "app": "com.google.Chrome"}]},
        fill_during_gate=False,
    )
    assert not is_error
    assert "card was filled" in text
