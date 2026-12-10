"""Run in an unlocked Mac test session with Max's Accessibility and Screen Recording grants."""

import asyncio
import re
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import FullAutoGate
from maxd.agent.tools.registry import ToolRegistry
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopService

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires Mac Accessibility"),
]

_BUNDLE = "com.apple.TextEdit"


async def _editor_ref(tools: ToolRegistry, token: str) -> str:
    end = monotonic() + 8
    while monotonic() < end:
        view = await tools.call(RunContext("fixture", "full_auto", None), "desktop_look", {})
        if not view.is_error:
            lines = view.text.splitlines()
            for line in lines:
                if "textarea" in line and token in line:
                    match = re.search(r"\[(a[0-9]+)\]", line)
                    if match:
                        return match.group(1)
        elif "System Settings → Privacy & Security" in view.text:
            pytest.fail(view.text)
        await asyncio.sleep(0.06)
    pytest.fail("The temporary TextEdit document did not appear in the frontmost view.")


def test_textedit_look_type_and_read(tmp_path: Path) -> None:
    marker = "max" + tmp_path.name[-10:]
    document = tmp_path / "max-desktop-test.txt"
    document.write_text(marker, encoding="utf-8")
    subprocess.run(["open", "-b", _BUNDLE, str(document)], check=True, timeout=5)

    async def scenario() -> None:
        service = DesktopService(MacDriver())
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            ref = await _editor_ref(tools, marker)
            result = await tools.call(
                RunContext("fixture", "full_auto", None),
                "desktop_act",
                {
                    "steps": [
                        {"action": "press", "ref": ref, "key": "end"},
                        {"action": "type", "ref": ref, "text": "max-test-entered"},
                    ]
                },
            )
            assert not result.is_error, result.text
            updated = await _editor_ref(tools, "max-test-entered")
            assert updated == ref
        finally:
            await service.close()

    asyncio.run(scenario())
