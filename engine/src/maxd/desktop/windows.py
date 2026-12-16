"""The windows a look reads: the focused one, its sheets and the app's dialogs.

Dialogs and sheets come first, with their buttons, because they are what
the app waits on. A system dialog (``AXSystemDialog``) is never read into
a view: the walk stops at it, and the guard refuses input into it.
"""

import logging
import time
from dataclasses import replace

from maxd.desktop.ax import AX, Walk, app_element, attribute
from maxd.desktop.service import DesktopError
from maxd.desktop.settle import (
    SETTLE_CAP_SECONDS,
    SETTLE_INTERVAL_SECONDS,
    tree_digest,
    wait_until_settled,
)
from maxd.desktop.view import AxNode
from maxd.desktop.window_root import APP_ROOT_KEY

_LOG = logging.getLogger(__name__)
#: A window subrole whose window a look lists beside the focused one.
DIALOG_SUBROLE = "AXDialog"
SHEET_ROLE = "AXSheet"
_DIALOG_WINDOW_LIMIT = 8
#: A digest read is cheaper than a look: it only has to notice change.
_DIGEST_WALK_SECONDS = 0.4


def modal_first(window: AxNode, dialogs: tuple[AxNode, ...]) -> AxNode:
    """``window`` with its sheets first; with dialog windows, a root listing them first."""
    sheets = tuple(child for child in window.children if child.role == SHEET_ROLE)
    if sheets:
        rest = tuple(child for child in window.children if child.role != SHEET_ROLE)
        window = replace(window, children=sheets + rest)
    if not dialogs:
        return window
    return AxNode("AXApplication", APP_ROOT_KEY, children=(*dialogs, window))


def focused_window(ax: AX, root: object) -> object:
    window = attribute(ax, root, "AXFocusedWindow") or attribute(ax, root, "AXMainWindow")
    if window is None:
        raise DesktopError("No accessible window is open in this Mac app.")
    return window


def dialog_windows(ax: AX, root: object, window: object) -> tuple[object, ...]:
    """The app's dialog windows other than ``window``."""
    status, windows = ax.AXUIElementCopyAttributeValues(
        root, "AXWindows", 0, _DIALOG_WINDOW_LIMIT, None
    )
    if status != 0 or windows is None:
        return ()
    return tuple(
        other
        for other in windows
        if other != window
        and (
            attribute(ax, other, "AXSubrole") == DIALOG_SUBROLE
            or attribute(ax, other, "AXRole") == DIALOG_SUBROLE
        )
    )


def read_tree(ax: AX, root: object, walk: Walk) -> AxNode:
    """What a look shows of the app at ``root``: dialogs and sheets, then the window."""
    window = focused_window(ax, root)
    node = walk.branch(window, 0)
    if node is None:
        raise DesktopError("The Mac app did not return an accessible window.")
    dialogs = tuple(
        found
        for other in dialog_windows(ax, root, window)
        if (found := walk.branch(other, 0)) is not None
    )
    return modal_first(node, dialogs)


def live_digest(ax: AX, pid: int) -> str:
    """The digest of what a look would show now, for the settle wait.

    A window that cannot be read (the step closed it, or quit the app) is
    a state like any other: two such reads in a row have settled, and the
    look after the step reports why it cannot read the app.
    """
    walk = Walk(ax, {}, 1, time.monotonic() + _DIGEST_WALK_SECONDS)
    try:
        return tree_digest(read_tree(ax, app_element(ax, pid), walk))
    except DesktopError as error:
        return f"unreadable: {error}"


def settle(ax: AX, pid: int) -> None:
    """Wait until the app's window stops changing, at most the settle cap."""
    from maxd.agent.tools.step_timing import note_settle_ms, timing_active

    started = time.perf_counter() if timing_active() else None
    settled = wait_until_settled(
        lambda: live_digest(ax, pid),
        time.sleep,
        time.monotonic,
        SETTLE_INTERVAL_SECONDS,
        SETTLE_CAP_SECONDS,
    )
    if started is not None:
        note_settle_ms((time.perf_counter() - started) * 1000)
    if not settled:
        _LOG.info("desktop_settle_capped", extra={"pid": pid})
