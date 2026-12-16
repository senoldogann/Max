"""Expanding a region while the app also shows a dialog window.

Found by the owner on 2026-12-14: asked to look at T3 Code (an Electron app),
Max said it could read only the window buttons. The app shows a keyboard-layout
dialog window beside its main window, so the look's tree has the synthetic
application root (key 0) that lists dialogs first. The look remembered that
root's key as the window, while the expand check compares the focused window's
own key, so every expand was refused as stale and the dense window could never
be read past its skeleton.
"""

import asyncio
from time import monotonic

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.desktop.service import DesktopService, Snapshot
from maxd.desktop.view import AxNode
from maxd.desktop.window_root import APP_ROOT_KEY, focused_window_key
from support.gates import FullAutoGate
from unit.test_desktop_look import DenseDriver

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


class DenseDriverBesideDialog(DenseDriver):
    """The dense window, read while the app also shows a small dialog window."""

    def read(self, app: str | None) -> Snapshot:
        snapshot = super().read(app)
        dialog = AxNode(
            "AXWindow",
            900,
            subrole="AXDialog",
            children=(AxNode("AXButton", 901, title="com.apple.keylayout.Finnish"),),
        )
        root = AxNode("AXApplication", APP_ROOT_KEY, children=(dialog, snapshot.root))
        return Snapshot(snapshot.app, snapshot.pid, root, snapshot.truncated)


def _region_ref(text: str, label: str) -> str:
    line = next(line for line in text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


def test_a_region_expands_while_the_app_shows_a_dialog_window() -> None:
    async def scenario() -> None:
        service = DesktopService(DenseDriverBesideDialog(), monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate(), None).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            assert not looked.is_error
            assert "# dense window" in looked.text
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            assert not expanded.is_error, expanded.text
            assert '"Inbox"' in expanded.text
        finally:
            await service.close()

    asyncio.run(scenario())


def test_the_focused_window_key_skips_the_synthetic_application_root() -> None:
    window = AxNode("AXWindow", 514, title="Inbox")
    dialog = AxNode("AXWindow", 900, subrole="AXDialog")
    assert focused_window_key(window) == 514
    assert (
        focused_window_key(AxNode("AXApplication", APP_ROOT_KEY, children=(dialog, window))) == 514
    )
