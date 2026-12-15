"""New native desktop steps, under the same focused-app checks as click."""

import time
from collections.abc import Callable
from functools import partial
from typing import cast

from maxd.action_identity import DESKTOP_TARGET_CHANGED
from maxd.desktop.ax import AX, attribute
from maxd.desktop.background import AX_NOTE
from maxd.desktop.input import Step, modifier_flags
from maxd.desktop.input_guard import guard_control
from maxd.desktop.native_input import Events, paste_text
from maxd.desktop.pointer_gestures import (
    Endpoint,
    PointerEvents,
    drag,
    hover,
    pointer_press,
    set_value,
)
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode, label_of

EXTRA_CONTROLS = frozenset({"double_click", "right_click", "hover", "drag", "set_value", "paste"})
#: The path note of a ref-bound gesture (merge of main into task 609):
#: pid-targeted events after the target is in front, as before the
#: background paths; set_value and paste are accessibility writes. Paste
#: is here so it never reaches the key-event or background driver paths
#: (task 631): a field that refuses AXSelectedText refuses the paste.
GESTURE_NOTE = "Path: pid (ref-bound gesture)"


def _children(ax: AX, source: object) -> tuple[object, ...]:
    status, children = ax.AXUIElementCopyAttributeValues(source, "AXChildren", 0, 100, None)
    if status != 0 or children is None:
        return ()
    if len(children) == 100:
        raise DesktopError("The context menu could not be enumerated uniquely.")
    return tuple(children)


def _attached_menus(ax: AX, source: object) -> tuple[object, ...]:
    return tuple(
        child for child in _children(ax, source) if attribute(ax, child, "AXRole") == "AXMenu"
    )


def _fresh_menu(ax: AX, endpoint: Endpoint, previous: tuple[object, ...], source: object) -> object:
    for _ in range(6):
        current, _ = endpoint()
        if current == source:
            menus = [menu for menu in _attached_menus(ax, source) if menu not in previous]
            if len(menus) == 1:
                return menus[0]
            if len(menus) > 1:
                break
        time.sleep(0.03)
    raise DesktopError("No unique context menu was attached to that control. Look again.")


def choose_context(ax: AX, endpoint: Endpoint, open_menu: Callable[[], None], option: str) -> None:
    element, _node = endpoint()
    before = _attached_menus(ax, element)
    open_menu()
    menu = _fresh_menu(ax, endpoint, before, element)
    current, _ = endpoint()
    if current != element or menu not in _attached_menus(ax, current):
        raise DesktopError("The context menu changed. Look again.")

    def titled_items() -> list[object]:
        return [
            item
            for item in _children(ax, menu)
            if attribute(ax, item, "AXRole") == "AXMenuItem"
            and attribute(ax, item, "AXTitle") == option
        ]

    items = titled_items()
    if len(items) != 1 or attribute(ax, items[0], "AXEnabled") is not True:
        raise DesktopError("The context menu has no unique enabled item with that exact title.")
    endpoint()
    if (
        menu not in _attached_menus(ax, element)
        or titled_items() != items
        or attribute(ax, items[0], "AXEnabled") is not True
    ):
        raise DesktopError("The context menu item changed. Look again.")
    if ax.AXUIElementPerformAction(items[0], "AXPress") != 0:
        raise DesktopError("The Mac did not confirm the context item. Look again.")


type NativeTarget = tuple[object, AxNode, AxNode]


def bound_endpoint(
    ax: AX,
    root: object,
    check_window: Callable[[], None],
    live: Callable[[], bool],
    target: NativeTarget,
) -> tuple[object, AxNode]:
    item, prior, reference = target
    check_window()
    actual = guard_control(ax, root, item, prior, live)
    if (actual.role, label_of(actual)) != (reference.role, label_of(reference)):
        raise DesktopError(DESKTOP_TARGET_CHANGED)
    return item, actual


def send_extra(
    ax: AX,
    events: Events,
    root: object,
    pid: int,
    step: Step,
    check_window: Callable[[], None],
    live: Callable[[], bool],
    source: NativeTarget,
    destination: NativeTarget | None,
) -> str:
    """Dispatch a ref-bound gesture, each endpoint re-bound and re-guarded
    (window, protected document, control) right before it is used; its
    path note."""
    dispatch_extra(
        ax,
        cast(PointerEvents, events),
        root,
        pid,
        step,
        partial(bound_endpoint, ax, root, check_window, live),
        source,
        destination,
    )
    return AX_NOTE if step.action in {"set_value", "paste"} else GESTURE_NOTE


def dispatch_extra(
    ax: AX,
    events: PointerEvents,
    root: object,
    pid: int,
    step: Step,
    prepare: Callable[[NativeTarget], tuple[object, AxNode]],
    source: NativeTarget,
    destination: NativeTarget | None,
) -> None:
    extra_control(
        ax,
        events,
        root,
        pid,
        step,
        partial(prepare, source),
        partial(prepare, destination) if destination else None,
    )


def extra_control(
    ax: AX,
    events: PointerEvents,
    root: object,
    pid: int,
    step: Step,
    source: Endpoint,
    destination: Endpoint | None,
) -> None:
    match step.action:
        case "double_click":
            pointer_press(ax, events, pid, source, double=True)
        case "right_click":

            def open_menu() -> None:
                pointer_press(ax, events, pid, source, right=True)

            if step.option is not None:
                choose_context(ax, source, open_menu, step.option)
            else:
                open_menu()
        case "click":
            pointer_press(ax, events, pid, source, flags=modifier_flags(step.modifiers))
        case "hover":
            hover(ax, events, pid, source)
        case "drag" if destination is not None:
            drag(ax, events, pid, source, destination)
        case "set_value" if step.text is not None:
            set_value(ax, root, source, step.text)
        case "paste" if step.text is not None:
            # The endpoint re-binds and re-guards the field, then the
            # focus is checked again right before the write.
            element, node = source()
            paste_text(ax, root, element, node, step.text)
        case _:
            raise DesktopError("The desktop gesture is missing its approved target.")
