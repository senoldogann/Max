"""Menu bar paths and popup buttons, pressed through accessibility.

A menu step walks the app's ``AXMenuBar`` by title and presses the last
item with ``AXPress``, without coordinates and without opening a menu on
screen. The Apple menu (the bar's first item: Shut Down, Log Out, Force
Quit) is never walked. A select step opens a popup button's menu and
presses the item with the given title.
"""

import time
from collections.abc import Callable, Sequence

from maxd.desktop.ax import AX, attribute
from maxd.desktop.service import ACTION_STOPPED, DesktopError
from maxd.desktop.view import AxNode, clean

_POPUP_OPEN_SECONDS = 1.0
_POPUP_POLL_SECONDS = 0.05
_LISTED_TITLES = 30
_LISTED_TITLE_CHARS = 40


def title_key(title: str) -> str:
    """A menu title as it is matched: flat, case-folded, "..." read as "…"."""
    return clean(title).casefold().replace("...", "…")


def match_title(titles: Sequence[str], wanted: str) -> int | None:
    """The index of the one title equal to ``wanted``; None when none or several are."""
    key = title_key(wanted)
    found = [index for index, title in enumerate(titles) if title_key(title) == key]
    return found[0] if len(found) == 1 else None


def listed(titles: Sequence[str]) -> str:
    """The titles an error names, so the model can correct its path."""
    shown = [f'"{clean(t)[:_LISTED_TITLE_CHARS]}"' for t in titles if clean(t)]
    return ", ".join(shown[:_LISTED_TITLES]) or "none"


def _children(ax: AX, element: object) -> tuple[object, ...]:
    status, children = ax.AXUIElementCopyAttributeValues(element, "AXChildren", 0, 500, None)
    return tuple(children) if status == 0 and children is not None else ()


def _title(ax: AX, element: object) -> str:
    raw = attribute(ax, element, "AXTitle")
    return raw if isinstance(raw, str) else ""


def _submenu(ax: AX, item: object) -> object | None:
    return next(
        (child for child in _children(ax, item) if attribute(ax, child, "AXRole") == "AXMenu"),
        None,
    )


def _press(ax: AX, element: object, what: str) -> None:
    if attribute(ax, element, "AXEnabled") is False:
        raise DesktopError(f"The menu item {what} is disabled right now.")
    if ax.AXUIElementPerformAction(element, "AXPress") != 0:
        raise DesktopError(f"The Mac app did not confirm {what}. Look again.")


def _pick(ax: AX, items: tuple[object, ...], wanted: str, where: str) -> object:
    titles = [_title(ax, item) for item in items]
    index = match_title(titles, wanted)
    if index is None:
        raise DesktopError(
            f'There is no single menu item "{wanted}" {where}. Items: {listed(titles)}.'
        )
    return items[index]


def choose_menu_item(ax: AX, app: object, path: Sequence[str], ready: Callable[[], None]) -> None:
    """Press the item at ``path`` (menu bar title first) in the app's menu bar."""
    bar = attribute(ax, app, "AXMenuBar")
    if bar is None:
        raise DesktopError("This Mac app has no menu bar.")
    # The first bar item is the Apple menu, which belongs to the system.
    level = _children(ax, bar)[1:]
    for depth, wanted in enumerate(path):
        where = "in the menu bar" if depth == 0 else "under " + " > ".join(path[:depth])
        item = _pick(ax, level, wanted, where)
        if depth == len(path) - 1:
            ready()
            _press(ax, item, " > ".join(path))
            return
        menu = _submenu(ax, item)
        if menu is None:
            raise DesktopError(f"{' > '.join(path[: depth + 1])} has no submenu.")
        level = _children(ax, menu)


def _open_popup_menu(ax: AX, element: object, live: Callable[[], bool]) -> object:
    if not live():
        raise DesktopError(ACTION_STOPPED)
    if ax.AXUIElementPerformAction(element, "AXPress") != 0:
        raise DesktopError("The popup button did not open. Look again.")
    deadline = time.monotonic() + _POPUP_OPEN_SECONDS
    while time.monotonic() < deadline:
        if (menu := _submenu(ax, element)) is not None:
            return menu
        if not live():
            raise DesktopError(ACTION_STOPPED)
        time.sleep(_POPUP_POLL_SECONDS)
    raise DesktopError("The popup button's menu did not appear. Look again.")


def select_option(
    ax: AX, element: object, node: AxNode, option: str, live: Callable[[], bool]
) -> None:
    """Choose ``option`` in a popup button; the menu is closed again on a miss."""
    if node.role != "AXPopUpButton":
        raise DesktopError("Select works on a popup button; click other controls.")
    menu = _open_popup_menu(ax, element, live)
    items = _children(ax, menu)
    try:
        item = _pick(ax, items, option, f'in "{node.title or node.description}"')
        if not live():
            raise DesktopError(ACTION_STOPPED)
    except DesktopError:
        ax.AXUIElementPerformAction(menu, "AXCancel")
        raise
    _press(ax, item, f'"{option}"')
    value = attribute(ax, element, "AXValue")
    if isinstance(value, str) and title_key(value) != title_key(option):
        raise DesktopError("The popup button did not take the option. Look again.")
