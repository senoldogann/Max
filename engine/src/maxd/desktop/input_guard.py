"""Live focus and control checks before an approved native input."""

import re
import time
from collections.abc import Callable
from pathlib import Path

from maxd.action_identity import DESKTOP_TARGET_CHANGED
from maxd.desktop.apps import AppInfo
from maxd.desktop.ax import AX, attribute, read_node
from maxd.desktop.focus import max_pids, targets_max
from maxd.desktop.opening import checked_sleep
from maxd.desktop.protected import PROTECTED_INPUT_DENIED, input_refused, system_refused
from maxd.desktop.service import (
    ACTION_STOPPED,
    MAX_BUNDLE_IDS,
    SELF_CONTROL_DENIED,
    DesktopError,
    DesktopRefusal,
    hard_denied,
)
from maxd.desktop.view import AxNode
from maxd.desktop.windows import DIALOG_SUBROLE, SHEET_ROLE, dialog_windows

_BUNDLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{1,199}\Z")
_NOT_CONTROLLABLE = "This Mac app is not available for desktop control."
_UNSAFE_SUBROLES = frozenset({"AXSystemDialog", "AXFloatingWindow"})
SYSTEM_DIALOG_REFUSAL = "Handle the Mac dialog yourself before continuing."
SHEET_OPEN = "A dialog is open in this Mac app. Look again and answer it first."
TAINTED_DIALOG_REFUSAL = (
    "Max cannot verify the destination of this Mac dialog after reading outside content. "
    "Please finish this dialog yourself before continuing."
)
_ANCESTOR_LIMIT = 25
_FOCUS_POLLS = 5
_FOCUS_POLL_S = 0.02


def controllable_bundle(app: AppInfo) -> str:
    """The app's bundle ID, when desktop control may target it at all.

    A system-refused app is a hard deny with its typed refusal; an app
    without a well-formed bundle ID is an ordinary failure.
    """
    bundle = app.bundle_id
    if bundle and system_refused(bundle):
        raise DesktopRefusal(_NOT_CONTROLLABLE, hard_denied(bundle))
    if not bundle or not _BUNDLE_ID.fullmatch(bundle):
        raise DesktopError(_NOT_CONTROLLABLE)
    return bundle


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


def _require_no_secure_focus(ax: AX, root: object) -> None:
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
        if subrole in _UNSAFE_SUBROLES:
            raise DesktopError(SYSTEM_DIALOG_REFUSAL)
        if role in (SHEET_ROLE, DIALOG_SUBROLE) or subrole == DIALOG_SUBROLE:
            in_modal = True
        if role in ("AXWindow", DIALOG_SUBROLE):
            break
        here = attribute(ax, here, "AXParent")
    return tuple(chain), in_modal


def _require_live(live: Callable[[], bool]) -> None:
    if not live():
        raise DesktopError(ACTION_STOPPED)


def _input_window(ax: AX, root: object, live: Callable[[], bool]) -> object:
    _require_live(live)
    window = _focused_window(ax, root, live)
    _require_no_secure_focus(ax, root)
    if attribute(ax, window, "AXSubrole") in _UNSAFE_SUBROLES:
        raise DesktopError(SYSTEM_DIALOG_REFUSAL)
    return window


def guard_app_input(ax: AX, root: object, live: Callable[[], bool]) -> None:
    """Whole-app input must not run while a dialog holds the focused window."""
    window = _input_window(ax, root, live)
    if (
        attribute(ax, window, "AXRole") in (SHEET_ROLE, DIALOG_SUBROLE)
        or attribute(ax, window, "AXSubrole") == DIALOG_SUBROLE
        or _has_sheet(ax, window)
        or dialog_windows(ax, root, window)
    ):
        raise DesktopError(SHEET_OPEN)
    _require_live(live)


def guard_control(
    ax: AX,
    root: object,
    element: object,
    expected: AxNode,
    live: Callable[[], bool],
    *,
    tainted: bool = False,
) -> AxNode:
    """Read the live target, including an app-owned sheet or dialog, before input."""
    window = _input_window(ax, root, live)
    chain, in_modal = _ancestors(ax, element)
    if in_modal and tainted:
        raise DesktopError(TAINTED_DIALOG_REFUSAL)
    top = chain[-1] if chain else None
    if top is None or (
        window not in chain and (not in_modal or top not in dialog_windows(ax, root, window))
    ):
        raise DesktopError("This Mac control is no longer in the focused window.")
    if not in_modal and (_has_sheet(ax, top) or dialog_windows(ax, root, window)):
        raise DesktopError(SHEET_OPEN)
    node = read_node(ax, element, expected.key, False)
    if (
        node.secure()
        or not node.enabled
        or (node.subrole, node.frame) != (expected.subrole, expected.frame)
    ):
        raise DesktopError(DESKTOP_TARGET_CHANGED)
    _require_live(live)
    return node


def require_not_max(front: AppInfo | None, target: AppInfo) -> None:
    """Refuse Max itself by both bundle ID and the live front app's pid."""
    fronts = [] if front is None else [(front.bundle_id, front.pid)]
    own_pids = max_pids(fronts, MAX_BUNDLE_IDS)
    if targets_max(target.bundle_id, target.pid, MAX_BUNDLE_IDS, own_pids):
        raise DesktopRefusal(SELF_CONTROL_DENIED, hard_denied(target.bundle_id or ""))


def require_not_protected(
    ax: AX, root: object, bundle: str, home: Path, data_dir: Path, *, tainted: bool = False
) -> None:
    """A document swapped in after approval still cannot receive protected input."""
    window = attribute(ax, root, "AXFocusedWindow")
    document = attribute(ax, window, "AXDocument") if window is not None else None
    if input_refused(bundle, document, home, data_dir, tainted=tainted):
        raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
