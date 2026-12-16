"""Task 330, on a real Mac: a menu step opens a TextEdit sheet and a click answers it.

Run in an unlocked Mac session with Max's Accessibility and Screen Recording
grants, with TextEdit closed: the test starts its own instance on a
temporary rich-text document and ends it afterwards.
"""

import asyncio
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.registry import ToolRegistry
from maxd.desktop.mac import MacDriver
from maxd.desktop.permissions import read_permissions
from maxd.desktop.service import DesktopService
from support.gates import FullAutoGate


def _grants_missing() -> bool:
    if sys.platform != "darwin":
        return True
    permissions = read_permissions()
    return permissions.accessibility != "granted" or permissions.screen_recording != "granted"


pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(
        _grants_missing(), reason="requires Mac Accessibility and Screen Recording grants"
    ),
]

_BUNDLE = "com.apple.TextEdit"
_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _textedit_pids() -> set[int]:
    found = subprocess.run(["pgrep", "-x", "TextEdit"], capture_output=True, text=True, timeout=5)
    return {int(pid) for pid in found.stdout.split()}


def _open_own_textedit(document: Path) -> int:
    if running := _textedit_pids():
        pytest.skip(f"TextEdit is open (pids {sorted(running)}); close it to run this test.")
    # In English whatever the Mac's language, so the menu and button titles are known.
    subprocess.run(
        ["open", "-F", "-b", _BUNDLE, str(document), "--args", "-AppleLanguages", "(en)"],
        check=True,
        timeout=5,
    )
    end = monotonic() + 5
    while monotonic() < end:
        if started := _textedit_pids():
            return started.pop()
        sleep(0.05)
    pytest.fail("TextEdit did not start for the test document within 5 seconds.")


def _end_textedit(pid: int) -> None:
    os.kill(pid, signal.SIGTERM)
    end = monotonic() + 5
    while monotonic() < end and pid in _textedit_pids():
        sleep(0.05)


def _ref_of(view: str, pattern: str) -> str | None:
    for line in view.splitlines():
        match = re.search(r"\[(a[0-9]+)\]", line)
        if match and re.search(pattern, line):
            return match.group(1)
    return None


def _line_of(view: str, needle: str) -> int:
    for index, line in enumerate(view.splitlines()):
        if needle in line:
            return index
    pytest.fail(f"{needle!r} is not in the view:\n{view}")


async def _look_until(tools: ToolRegistry, pattern: str) -> str:
    end = monotonic() + 8
    seen = ""
    while monotonic() < end:
        view = await tools.call(_RUN, "desktop_look", {"app": _BUNDLE})
        seen = view.text
        if "System Settings → Privacy & Security" in seen:
            pytest.fail(seen)
        if not view.is_error and re.search(pattern, seen):
            return seen
        await asyncio.sleep(0.1)
    pytest.fail(f"TextEdit never showed {pattern!r}. Last look:\n{seen}")


def test_make_plain_text_sheet_is_listed_first_and_cancel_keeps_the_document(
    tmp_path: Path,
) -> None:
    marker = "max" + tmp_path.name[-10:]
    document = tmp_path / "max-dialog-test.rtf"
    document.write_text(
        r"{\rtf1\ansi{\fonttbl\f0\fswiss Helvetica;}\f0\b " + marker + r"\b0}", encoding="utf-8"
    )
    original = document.read_bytes()
    pid = _open_own_textedit(document)

    async def scenario() -> None:
        service = DesktopService(MacDriver(tmp_path / "data"), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            await _look_until(tools, marker)
            opened = await tools.call(
                _RUN,
                "desktop_act",
                {"steps": [{"action": "menu", "path": ["Format", "Make Plain Text"]}]},
            )
            assert not opened.is_error, opened.text
            view = opened.text if "Cancel" in opened.text else await _look_until(tools, "Cancel")
            cancel = _ref_of(view, r'button "Cancel"')
            assert cancel is not None, view
            # The sheet is the first element of the view, its buttons inside it.
            # (TextEdit hides the rest of the window from accessibility while
            # the sheet is up.)
            first = _line_of(view, "<untrusted-desktop") + 1
            assert " sheet " in view.splitlines()[first], view
            assert _line_of(view, f"[{cancel}]") > first, view
            answered = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": cancel}]}
            )
            assert not answered.is_error, answered.text
            assert 'button "Cancel"' not in answered.text, answered.text
            assert marker in answered.text, answered.text
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
        # Still rich text: Make Plain Text is still offered, and the file is untouched.
        assert document.read_bytes() == original
    finally:
        _end_textedit(pid)
