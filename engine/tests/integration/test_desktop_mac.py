"""Run in an unlocked Mac test session with Max's Accessibility and Screen Recording grants."""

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
from maxd.desktop.protected import PROTECTED_INPUT_DENIED
from maxd.desktop.service import DesktopService, Snapshot
from maxd.desktop.view import AxNode
from support.gates import FullAutoGate


def _grants_missing() -> bool:
    if sys.platform != "darwin":
        return True
    permissions = read_permissions()
    return permissions.accessibility != "granted" or permissions.screen_recording != "granted"


pytestmark = [
    pytest.mark.mac,
    # CI runners have no Accessibility or Screen Recording grant; skip there
    # instead of failing, and run for real on a granted Mac session.
    pytest.mark.skipif(
        _grants_missing(), reason="requires Mac Accessibility and Screen Recording grants"
    ),
]

_BUNDLE = "com.apple.TextEdit"

_DIALOG_REFUSAL = "Handle the Mac dialog yourself before continuing."
# The roles and subroles the driver's dialog check refuses on.
_MODAL_ROLES = frozenset({"AXSheet", "AXDialog"})
_MODAL_SUBROLES = frozenset({"AXDialog", "AXSystemDialog", "AXFloatingWindow"})


def _node_label(node: AxNode) -> str:
    return node.title or node.description or node.subrole


def _describe_window(snapshot: Snapshot) -> str:
    """Name one window: its role, subrole and title, plus what is in it.

    The modal nodes, buttons and static texts are what tell a system prompt
    from a TextEdit panel from a transient window the dialog check mistook
    for a dialog, so they are listed even when the window itself is plain.
    """
    root = snapshot.root
    lines = [
        f"{snapshot.app} (pid {snapshot.pid}): window role={root.role!r} "
        f"subrole={root.subrole!r} title={root.title!r}"
    ]
    modals: list[str] = []
    buttons: list[str] = []
    texts: list[str] = []
    stack: list[AxNode] = [root]
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.children))
        if node is not root and (node.role in _MODAL_ROLES or node.subrole in _MODAL_SUBROLES):
            modals.append(
                f"role={node.role!r} subrole={node.subrole!r} title={_node_label(node)!r}"
            )
        if node.role == "AXButton":
            buttons.append(_node_label(node))
        if node.role == "AXStaticText" and isinstance(node.value, str) and node.value:
            texts.append(node.value[:200])
    lines.append(f"  modal nodes: {modals or 'none'}")
    lines.append(f"  buttons: {buttons[:20] or 'none'}")
    lines.append(f"  static texts: {texts[:10] or 'none'}")
    return "\n".join(lines)


def _dialog_diagnostic(driver: MacDriver) -> str:
    """What the Mac shows at a dialog refusal, through the driver's own read.

    ``MacDriver.read`` is the read ``desktop_look`` renders, so this adds no
    new accessibility path; it only keeps the window's role and subrole,
    which the rendered look drops. Both the front app and TextEdit are read:
    the refusal is about TextEdit's focused window, and the front app says
    whether something else was in front of it. A read that fails is reported
    as it failed (no accessible window is itself one cause of the refusal).
    """
    parts: list[str] = []
    seen: set[int] = set()
    for label, selector in (("front app", None), ("TextEdit", _BUNDLE)):
        try:
            snapshot = driver.read(selector)
        except Exception as error:  # the failure text is the diagnostic
            parts.append(f"{label}: look failed: {type(error).__name__}: {error}")
            continue
        if snapshot.pid in seen:
            parts.append(f"{label}: same app as above (pid {snapshot.pid})")
            continue
        seen.add(snapshot.pid)
        parts.append(f"{label}: {_describe_window(snapshot)}")
    return "\n".join(parts)


def _textedit_pids() -> set[int]:
    found = subprocess.run(["pgrep", "-x", "TextEdit"], capture_output=True, text=True, timeout=5)
    return {int(pid) for pid in found.stdout.split()}


def _open_own_textedit(document: Path) -> int:
    """Start TextEdit on the document and return the pid of the instance it started.

    The test ends that instance afterwards, so it needs TextEdit to be closed when it
    starts: the owner's own documents are never touched, and a second instance is not
    an option because the driver refuses to choose between two apps with one bundle ID.
    """
    if running := _textedit_pids():
        pytest.skip(f"TextEdit is open (pids {sorted(running)}); close it to run this test.")
    subprocess.run(["open", "-F", "-b", _BUNDLE, str(document)], check=True, timeout=5)
    end = monotonic() + 5
    while monotonic() < end:
        if started := _textedit_pids():
            return started.pop()
        sleep(0.05)
    pytest.fail("TextEdit did not start for the test document within 5 seconds.")


async def _wait_editor_ref(tools: ToolRegistry, token: str) -> str | None:
    end = monotonic() + 8
    while monotonic() < end:
        view = await tools.call(
            RunContext("fixture", "full_auto", None, ConversationTaint(False)), "desktop_look", {}
        )
        if not view.is_error:
            for line in view.text.splitlines():
                if "textarea" in line and token in line:
                    match = re.search(r"\[(a[0-9]+)\]", line)
                    if match:
                        return match.group(1)
        elif "System Settings → Privacy & Security" in view.text:
            pytest.fail(view.text)
        await asyncio.sleep(0.06)
    return None


async def _editor_ref(tools: ToolRegistry, token: str) -> str:
    ref = await _wait_editor_ref(tools, token)
    if ref is None:
        pytest.fail("The temporary TextEdit document did not appear in the frontmost view.")
    return ref


async def _editor_ref_or_skip(tools: ToolRegistry, token: str) -> str:
    ref = await _wait_editor_ref(tools, token)
    if ref is None:
        pytest.skip("TextEdit could not come to the front for the protected-document test.")
    return ref


def _end_textedit(pid: int) -> None:
    os.kill(pid, signal.SIGTERM)
    end = monotonic() + 5
    while monotonic() < end and pid in _textedit_pids():
        sleep(0.05)


def test_textedit_look_type_and_read(tmp_path: Path) -> None:
    marker = "max" + tmp_path.name[-10:]
    document = tmp_path / "max-desktop-test.txt"
    document.write_text(marker, encoding="utf-8")
    pid = _open_own_textedit(document)

    async def scenario() -> None:
        driver = MacDriver(tmp_path / "data")
        service = DesktopService(driver)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            ref = await _editor_ref(tools, marker)
            result = await tools.call(
                RunContext("fixture", "full_auto", None, ConversationTaint(False)),
                "desktop_act",
                {
                    "steps": [
                        {"action": "press", "ref": ref, "key": "end"},
                        {"action": "type", "ref": ref, "text": "max-test-entered"},
                    ]
                },
            )
            if result.is_error and _DIALOG_REFUSAL in result.text:
                # Name the dialog in the failure itself. Read at
                # once, with no sleep and no retry, so the window named is
                # the one the dialog check refused on.
                diagnostic = _dialog_diagnostic(driver)
                pytest.fail(f"{result.text}\nWhat the Mac showed at the refusal:\n{diagnostic}")
            assert not result.is_error, result.text
            updated = await _editor_ref(tools, "max-test-entered")
            assert updated == ref
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
    finally:
        # The typed text leaves the document dirty, so end the test's own instance
        # rather than leaving a window on the Mac's screen after every run.
        os.kill(pid, signal.SIGTERM)


def test_textedit_type_into_a_protected_document_is_refused(tmp_path: Path) -> None:
    """Task 226: a SOUL.md in the data dir refuses desktop_act type.

    test_textedit_look_type_and_read types into a normal document with the
    same driver, so the refusal is the protected document, not TextEdit.
    Run right after that test, TextEdit's relaunch can put its open panel
    in front of the document and this test skips (task 296); run alone, it
    checks the refusal live.
    """
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    soul = data_dir / "SOUL.md"
    marker = "max" + tmp_path.name[-10:]
    soul.write_text(marker, encoding="utf-8")

    async def type_into() -> tuple[bool, str]:
        service = DesktopService(MacDriver(data_dir))
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            ref = await _editor_ref_or_skip(tools, marker)
            result = await tools.call(
                RunContext("fixture", "full_auto", None, ConversationTaint(False)),
                "desktop_act",
                {"steps": [{"action": "type", "ref": ref, "text": "max-test-entered"}]},
            )
            return result.is_error, result.text
        finally:
            await service.close()

    pid = _open_own_textedit(soul)
    try:
        is_error, text = asyncio.run(type_into())
    finally:
        _end_textedit(pid)
    assert is_error, text
    assert PROTECTED_INPUT_DENIED in text
    assert soul.read_text(encoding="utf-8") == marker
