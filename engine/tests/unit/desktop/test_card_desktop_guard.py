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
from maxd.desktop.service import DesktopService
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
