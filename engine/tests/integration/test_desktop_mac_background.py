"""Task 609 Mac check: background input steals no focus.

Run on a granted Mac with TextEdit closed:
``uv run pytest -m mac tests/integration/test_desktop_mac_background.py``
from ``engine/``, plus ``uv run python bench/desktop_act.py``.
"""

import asyncio
import subprocess
from pathlib import Path
from time import monotonic

import pytest
from test_desktop_mac import (
    TEXTEDIT_BUNDLE,
    editor_ref,
    end_textedit,
    grants_missing,
    open_own_textedit,
)

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.registry import JsonObject, JsonValue, ToolRegistry
from maxd.desktop.cua import DEFAULT_PATH, CuaUnavailable, refusal_of
from maxd.desktop.cua_check import find_binary
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from support.gates import FullAutoGate

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(
        grants_missing(), reason="requires Mac Accessibility and Screen Recording grants"
    ),
]


def _cua_available() -> bool:
    try:
        version, team = find_binary(Path(DEFAULT_PATH))
    except CuaUnavailable:
        return False
    return refusal_of(team, version) is None


async def _finder_in_front(driver: MacDriver) -> None:
    """Another app in front: TextEdit is now the background window."""
    subprocess.run(["open", "-a", "Finder"], check=True, timeout=5)
    end = monotonic() + 5
    while monotonic() < end and driver.identify(None) != "com.apple.finder":
        await asyncio.sleep(0.05)
    if driver.identify(None) != "com.apple.finder":
        pytest.skip("Finder did not come to the front for the background test.")


def _background_steps(ref: str) -> list[JsonValue]:
    steps: list[JsonValue] = [
        {"action": "press", "ref": ref, "key": "end"},
        {"action": "type", "ref": ref, "text": "max-bg-entered"},
    ]
    if _cua_available():
        steps.append({"action": "click", "ref": ref})
    return steps


async def _act_in_background(tools: ToolRegistry, driver: MacDriver, ref: str) -> None:
    arguments: JsonObject = {"steps": _background_steps(ref)}
    result = await tools.call(
        RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
        "desktop_act",
        arguments,
    )
    assert not result.is_error, result.text
    assert "Path:" in result.text, result.text
    if _cua_available():
        assert "Path: cua" in result.text, result.text
    # The owner's front app never moved, and the text landed.
    assert driver.identify(None) == "com.apple.finder"
    view = await tools.call(
        RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
        "desktop_look",
        {"app": TEXTEDIT_BUNDLE},
    )
    assert "max-bg-entered" in view.text, view.text
    assert driver.identify(None) == "com.apple.finder"


def test_background_textedit_type_and_click_steal_no_focus(tmp_path: Path) -> None:
    """Task 609: act in a background TextEdit window, front app unchanged.

    The lead must run this on a granted Mac, with TextEdit closed first:
    ``uv run pytest -m mac tests/integration/test_desktop_mac_background.py``
    from ``engine/``, plus ``uv run python bench/desktop_act.py`` for the
    step-latency budget. Without cua-driver the click assertion is skipped
    cleanly and the type runs on the pid/ax path, still asserting that no
    focus was stolen.
    """
    marker = "max" + tmp_path.name[-10:]
    document = tmp_path / "max-desktop-background.txt"
    document.write_text(marker, encoding="utf-8")
    pid = open_own_textedit(document)

    async def scenario() -> None:
        driver = MacDriver(tmp_path / "data")
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            ref = await editor_ref(tools, marker)
            await _finder_in_front(driver)
            await _act_in_background(tools, driver, ref)
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
    finally:
        end_textedit(pid)
