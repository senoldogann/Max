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
    before = _textedit_pids()
    if before:
        pytest.skip(f"TextEdit is open (pids {sorted(before)}); close it to run this test.")
    subprocess.run(["open", "-F", "-b", _BUNDLE, str(document)], check=True, timeout=5)
    end = monotonic() + 5
    while monotonic() < end:
        started = _textedit_pids() - before
        if len(started) > 1:
            pytest.skip(f"TextEdit ownership is uncertain (new pids {sorted(started)}).")
        if started:
            return started.pop()
        sleep(0.05)
    pytest.fail("TextEdit did not start for the test document within 5 seconds.")


async def _focus_textedit(tools: ToolRegistry, end: float) -> None:
    """Bring TextEdit forward with the focus step (AX, then Launch Services; task 323)."""
    while monotonic() < end:
        result = await tools.call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "desktop_act",
            {"steps": [{"action": "focus", "app": _BUNDLE}]},
        )
        if not result.is_error:
            return
        if "System Settings → Privacy & Security" in result.text:
            pytest.fail(result.text)
        await asyncio.sleep(0.06)


async def _wait_editor_ref(tools: ToolRegistry, token: str) -> str | None:
    """The ref of TextEdit's text area holding ``token``, from a look named by bundle ID.

    A named look reads TextEdit wherever it is, so the test never depends on
    which app macOS left in front.
    """
    end = monotonic() + 8
    await _focus_textedit(tools, end)
    while monotonic() < end:
        view = await tools.call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "desktop_look",
            {"app": _BUNDLE},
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
        pytest.fail("The temporary TextEdit document did not appear in a look at TextEdit.")
    return ref


async def _editor_ref_or_skip(tools: ToolRegistry, token: str) -> str:
    ref = await _wait_editor_ref(tools, token)
    if ref is None:
        pytest.skip("TextEdit could not come to the front for the protected-document test.")
    return ref


def _capture_started_textedit(before: set[int], missing: str) -> int:
    """The one TextEdit pid the test started since ``before``.

    More than one new pid means the owner opened a window meanwhile, so
    ownership is uncertain and the test skips without ending any instance.
    """
    started = _textedit_pids() - before
    if not started:
        pytest.fail(missing)
    if len(started) > 1:
        pytest.skip(f"TextEdit ownership is uncertain (new pids {sorted(started)}).")
    return started.pop()


def _end_textedit(pid: int) -> None:
    """End the test's own TextEdit instance, never another one."""
    if pid not in _textedit_pids():
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    end = monotonic() + 5
    while monotonic() < end and pid in _textedit_pids():
        sleep(0.05)


@pytest.mark.mac_tcc
def test_textedit_look_type_and_read(tmp_path: Path) -> None:
    marker = "max" + tmp_path.name[-10:]
    document = tmp_path / "max-desktop-test.txt"
    document.write_text(marker, encoding="utf-8")
    pid = _open_own_textedit(document)

    async def scenario() -> None:
        driver = MacDriver(tmp_path / "data")
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            ref = await _editor_ref(tools, marker)
            result = await tools.call(
                RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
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
        _end_textedit(pid)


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
        service = DesktopService(MacDriver(data_dir), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            ref = await _editor_ref_or_skip(tools, marker)
            result = await tools.call(
                RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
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


def test_open_starts_textedit_and_a_named_look_sees_its_window(tmp_path: Path) -> None:
    """Task 323 (tasks 314 and 315): open launches an app that is not running and brings it
    forward through Launch Services and AX, from maxd in the background.

    TextEdit must be closed when it starts, as above; the instance the open step started is
    ended afterwards.
    """
    before = _textedit_pids()
    if before:
        pytest.skip(f"TextEdit is open (pids {sorted(before)}); close it to run this test.")
    owned: int | None = None

    async def scenario() -> None:
        nonlocal owned
        service = DesktopService(MacDriver(tmp_path / "data"), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            opened = await tools.call(
                RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
                "desktop_act",
                {"steps": [{"action": "open", "app": _BUNDLE}]},
            )
            if "System Settings → Privacy & Security" in opened.text:
                pytest.fail(opened.text)
            assert "Steps completed: 0" not in opened.text, opened.text
            owned = _capture_started_textedit(
                before, "TextEdit is not running after the open step."
            )
            end = monotonic() + 8
            seen = ""
            failed = True
            while monotonic() < end:
                view = await tools.call(
                    RunContext(
                        "fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)
                    ),
                    "desktop_look",
                    {"app": _BUNDLE},
                )
                seen, failed = view.text, view.is_error
                if not failed:
                    break
                await asyncio.sleep(0.06)
            # The open step already returns the window's view (#319), so
            # this look may be a diff against it instead of a full view; either
            # way it names TextEdit and carries a fenced view, not an error.
            # Found on main's macOS engine job after #403 landed (2026-12-14).
            assert not failed, seen
            assert seen.startswith(f"App: {_BUNDLE}\n"), seen
            assert "<untrusted-desktop" in seen, seen
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
    finally:
        if owned is not None:
            _end_textedit(owned)


def test_open_with_a_wrong_case_bundle_id_starts_textedit(tmp_path: Path) -> None:
    """Task 323: Launch Services resolves bundle IDs case-insensitively, so a
    wrong-case ID opens the app and reports success instead of "did not start".
    TextEdit must be closed when it starts, as above.
    """
    before = _textedit_pids()
    if before:
        pytest.skip(f"TextEdit is open (pids {sorted(before)}); close it to run this test.")
    owned: int | None = None

    async def scenario() -> None:
        nonlocal owned
        service = DesktopService(MacDriver(tmp_path / "data"), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            opened = await tools.call(
                RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
                "desktop_act",
                {"steps": [{"action": "open", "app": _BUNDLE.swapcase()}]},
            )
            if "System Settings → Privacy & Security" in opened.text:
                pytest.fail(opened.text)
            assert "Steps completed: 0" not in opened.text, opened.text
            owned = _capture_started_textedit(
                before, "TextEdit is not running after the open step."
            )
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
    finally:
        if owned is not None:
            _end_textedit(owned)


def test_open_by_a_refused_name_is_refused_and_launches_nothing(tmp_path: Path) -> None:
    """Task 323: the name Passwords resolves to com.apple.Passwords first, so
    the refusal runs on the resolved bundle ID and nothing starts.
    """

    async def scenario() -> None:
        service = DesktopService(MacDriver(tmp_path / "data"), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            result = await tools.call(
                RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
                "desktop_act",
                {"steps": [{"action": "open", "app": "Passwords"}]},
            )
            assert result.is_error, result.text
            assert "refused" in result.text, result.text
        finally:
            await service.close()

    asyncio.run(scenario())


def test_replace_textedit_value_and_verify_new_text_in_the_same_window(tmp_path: Path) -> None:
    """Task 610: real AX value replacement and exact verification on a temporary file."""
    previous = "max-task-610-native-before"
    new = "max-task-610-native-after"
    document = tmp_path / "replacement.txt"
    document.write_text(previous, encoding="utf-8")
    pid = _open_own_textedit(document)

    async def scenario() -> None:
        service = DesktopService(MacDriver(tmp_path / "data"), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            ref = await _editor_ref(tools, previous)
            result = await tools.call(
                RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
                "desktop_act",
                {
                    "steps": [
                        {"action": "set_value", "ref": ref, "text": new},
                        {"action": "expect_text", "text": new},
                    ]
                },
            )
            assert not result.is_error, result.text
            assert new in result.text
        finally:
            await service.close()

    try:
        asyncio.run(scenario())
    finally:
        _end_textedit(pid)


# Public names for the background-input Mac test in its own file.
TEXTEDIT_BUNDLE = _BUNDLE
editor_ref = _editor_ref
end_textedit = _end_textedit
grants_missing = _grants_missing
open_own_textedit = _open_own_textedit
