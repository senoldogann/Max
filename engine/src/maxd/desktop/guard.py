"""Checks a control must pass right before Max acts on it.

A sheet or a dialog of the target app may be operated: its buttons are
listed first in a look and a click presses them. A system dialog never
is, and while a sheet is open on the window, only the sheet's controls
may be operated, because the app waits on it.
"""

from maxd.action_identity import DESKTOP_TARGET_CHANGED
from maxd.desktop.ax import AX, attribute, read_node
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode
from maxd.desktop.windows import DIALOG_SUBROLE, SHEET_ROLE

SYSTEM_DIALOG_REFUSAL = "Handle the Mac dialog yourself before continuing."
SHEET_OPEN = "A dialog is open in this Mac app. Look again and answer it first."
_SYSTEM_SUBROLE = "AXSystemDialog"
_ANCESTOR_LIMIT = 25


def require_no_secure_focus(ax: AX, root: object) -> None:
    focused = attribute(ax, root, "AXFocusedUIElement")
    if focused is not None and attribute(ax, focused, "AXSubrole") == "AXSecureTextField":
        raise DesktopError("Mac desktop control is unavailable while a secure field is focused.")


def _has_sheet(ax: AX, window: object) -> bool:
    status, children = ax.AXUIElementCopyAttributeValues(window, "AXChildren", 0, 200, None)
    if status != 0 or children is None:
        return False
    return any(attribute(ax, child, "AXRole") == SHEET_ROLE for child in children)


def _ancestors(ax: AX, element: object) -> tuple[tuple[object, ...], bool]:
    """``element`` and its ancestors up to its window, and whether a sheet or dialog holds it."""
    chain: list[object] = []
    here: object | None = element
    in_modal = False
    for _ in range(_ANCESTOR_LIMIT):
        if here is None:
            break
        chain.append(here)
        role, subrole = attribute(ax, here, "AXRole"), attribute(ax, here, "AXSubrole")
        if subrole == _SYSTEM_SUBROLE:
            raise DesktopError(SYSTEM_DIALOG_REFUSAL)
        if role == SHEET_ROLE or subrole == DIALOG_SUBROLE:
            in_modal = True
        if role == "AXWindow":
            break
        here = attribute(ax, here, "AXParent")
    return tuple(chain), in_modal


def guard_control(ax: AX, root: object, element: object, expected: AxNode) -> AxNode:
    """The control's live node, once it is safe to operate; raises otherwise."""
    require_no_secure_focus(ax, root)
    window = attribute(ax, root, "AXFocusedWindow")
    if window is None or attribute(ax, window, "AXSubrole") == _SYSTEM_SUBROLE:
        raise DesktopError(SYSTEM_DIALOG_REFUSAL)
    # The focused window may be the window or, while a sheet is up, the sheet.
    chain, in_modal = _ancestors(ax, element)
    top = chain[-1] if chain else None
    in_dialog = top is not None and attribute(ax, top, "AXSubrole") == DIALOG_SUBROLE
    if top is None or (window not in chain and not in_dialog):
        raise DesktopError("This Mac control is no longer in the focused window.")
    if not in_modal and _has_sheet(ax, top):
        raise DesktopError(SHEET_OPEN)
    node = read_node(ax, element, expected.key, False)
    if (
        node.secure()
        or not node.enabled
        or (node.subrole, node.frame) != (expected.subrole, expected.frame)
    ):
        raise DesktopError(DESKTOP_TARGET_CHANGED)
    return node
