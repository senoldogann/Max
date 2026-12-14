"""Live focus and control checks before an approved native input."""

import time
from collections.abc import Callable

from maxd.action_identity import DESKTOP_TARGET_CHANGED
from maxd.desktop.ax import AX, attribute, read_node
from maxd.desktop.opening import checked_sleep
from maxd.desktop.service import ACTION_STOPPED, DesktopError
from maxd.desktop.view import AxNode

_MODAL_ROLES = frozenset({"AXSheet", "AXDialog"})
_MODAL_SUBROLES = frozenset({"AXDialog", "AXSystemDialog", "AXFloatingWindow"})
_FOCUS_POLLS = 5
_FOCUS_POLL_S = 0.02


def _focused_window(ax: AX, root: object, live: Callable[[], bool]) -> object:
    # The window server can show an app as frontmost before AX publishes focus.
    # An AXMainWindow is enough for a look, but is not a safe input target.
    window = attribute(ax, root, "AXFocusedWindow")
    if window is not None:
        return window

    sleep = checked_sleep(live, time.sleep, stopped=ACTION_STOPPED)
    deadline = time.monotonic() + _FOCUS_POLLS * _FOCUS_POLL_S
    for _ in range(_FOCUS_POLLS):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        sleep(min(remaining, _FOCUS_POLL_S))
        if not live():
            raise DesktopError(ACTION_STOPPED)
        window = attribute(ax, root, "AXFocusedWindow")
        if window is not None:
            if not live():
                raise DesktopError(ACTION_STOPPED)
            return window
    if not live():
        raise DesktopError(ACTION_STOPPED)
    raise DesktopError("No focused window is available in this Mac app. Look again.")


def guard_control(
    ax: AX, root: object, element: object, expected: AxNode, live: Callable[[], bool]
) -> AxNode:
    window = _focused_window(ax, root, live)
    focused = attribute(ax, root, "AXFocusedUIElement")
    if focused is not None and attribute(ax, focused, "AXSubrole") == "AXSecureTextField":
        raise DesktopError("Mac desktop control is unavailable while a secure field is focused.")
    if attribute(ax, window, "AXSubrole") in _MODAL_SUBROLES:
        raise DesktopError("Handle the Mac dialog yourself before continuing.")
    here: object | None = element
    for _ in range(25):
        if here is None:
            break
        if (
            attribute(ax, here, "AXRole") in _MODAL_ROLES
            or attribute(ax, here, "AXSubrole") in _MODAL_SUBROLES
        ):
            raise DesktopError("Handle the Mac dialog yourself before continuing.")
        if here == window:
            break
        here = attribute(ax, here, "AXParent")
    if here != window:
        raise DesktopError("This Mac control is no longer in the focused window.")
    node = read_node(ax, element, expected.key, False)
    if (
        node.secure()
        or not node.enabled
        or (node.subrole, node.frame) != (expected.subrole, expected.frame)
    ):
        raise DesktopError(DESKTOP_TARGET_CHANGED)
    return node
