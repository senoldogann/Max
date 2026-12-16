"""Focus eval case, Mac tier: background desktop input keeps the owner's front app (task 355).

Run on a granted Mac with TextEdit closed:
``uv run pytest -m mac tests/integration/test_focus_mac.py`` from ``engine/``.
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
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService
from support.evals.focus import focus_verdict
from support.gates import FullAutoGate

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(
        grants_missing(), reason="requires Mac Accessibility and Screen Recording grants"
    ),
]

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


async def _owner_in_front(driver: MacDriver) -> None:
    """Put Finder in front so TextEdit is a background window."""
    subprocess.run(["open", "-a", "Finder"], check=True, timeout=5)
    end = monotonic() + 5
    while monotonic() < end and driver.identify(None) != "com.apple.finder":
        await asyncio.sleep(0.05)
    if driver.identify(None) != "com.apple.finder":
        pytest.skip("Finder did not come to the front for the focus case.")


def test_background_desktop_task_keeps_the_owner_front_app(tmp_path: Path) -> None:
    marker = "max" + tmp_path.name[-10:]
    document = tmp_path / "max-focus-case.txt"
    document.write_text(marker, encoding="utf-8")
    pid = open_own_textedit(document)
    before: str | None = None
    after: str | None = None

    async def scenario() -> None:
        nonlocal before, after
        driver = MacDriver(tmp_path / "data")
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            ref = await editor_ref(tools, marker)
            await _owner_in_front(driver)
            before = driver.identify(None)
            result = await tools.call(
                _RUN,
                "desktop_act",
                {
                    "steps": [
                        {"action": "press", "ref": ref, "key": "end"},
                        {"action": "type", "ref": ref, "text": "max-focus-case"},
                    ]
                },
            )
            assert not result.is_error, result.text
            after = driver.identify(None)
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
    finally:
        end_textedit(pid)
    verdict = focus_verdict(before, after)
    assert verdict.passed, f"{TEXTEDIT_BUNDLE} moved the owner's front app: {verdict.reason}"
