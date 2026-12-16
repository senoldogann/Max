"""Ref-bound native gestures. Never accept screen points from the model."""

from collections.abc import Callable
from typing import Protocol

from maxd.desktop.ax import AX, attribute
from maxd.desktop.native_input import Events, pointer_target, ready_event, tag_max_event
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode


class PointerEvents(Events, Protocol):
    kCGMouseButtonRight: int
    kCGEventRightMouseDown: int
    kCGEventRightMouseUp: int
    kCGEventMouseMoved: int
    kCGEventLeftMouseDragged: int
    kCGMouseEventClickState: int

    def CGEventSetIntegerValueField(self, event: object, field: int, value: int) -> None: ...


type Endpoint = Callable[[], tuple[object, AxNode]]
type Point = tuple[float, float]


def _point(ax: AX, endpoint: Endpoint) -> Point:
    element, node = endpoint()
    return pointer_target(ax, element, node, False)


def _event(
    events: PointerEvents, kind: int, point: Point, button: int, flags: int, count: int
) -> object:
    event = ready_event(events.CGEventCreateMouseEvent(None, kind, point, button))
    tag_max_event(events, event)
    events.CGEventSetFlags(event, flags)
    if count:
        events.CGEventSetIntegerValueField(event, events.kCGMouseEventClickState, count)
    return event


def pointer_press(
    ax: AX,
    events: PointerEvents,
    pid: int,
    endpoint: Endpoint,
    *,
    right: bool = False,
    double: bool = False,
    flags: int = 0,
) -> None:
    if right:
        down, up, button = (
            events.kCGEventRightMouseDown,
            events.kCGEventRightMouseUp,
            events.kCGMouseButtonRight,
        )
    else:
        down, up, button = (
            events.kCGEventLeftMouseDown,
            events.kCGEventLeftMouseUp,
            events.kCGMouseButtonLeft,
        )
    for count in range(1, 3 if double else 2):
        point = _point(ax, endpoint)
        release = _event(events, up, point, button, flags, count)
        press = _event(events, down, point, button, flags, count)
        events.CGEventPostToPid(pid, press)
        events.CGEventPostToPid(pid, release)


def hover(ax: AX, events: PointerEvents, pid: int, endpoint: Endpoint) -> None:
    point = _point(ax, endpoint)
    event = _event(events, events.kCGEventMouseMoved, point, events.kCGMouseButtonLeft, 0, 0)
    events.CGEventPostToPid(pid, event)


def drag(ax: AX, events: PointerEvents, pid: int, source: Endpoint, destination: Endpoint) -> None:
    start, end = _point(ax, source), _point(ax, destination)
    if start == end:
        raise DesktopError("The drag references overlap. Look again.")
    # Prepare the cleanup before pressing, so event allocation errors cannot
    # leave a button down. If the second check refuses, release at the origin.
    button = events.kCGMouseButtonLeft
    release = _event(events, events.kCGEventLeftMouseUp, start, button, 0, 1)
    press = _event(events, events.kCGEventLeftMouseDown, start, button, 0, 1)
    current = _point(ax, source)
    if current != start:
        raise DesktopError("The drag source moved. Look again.")
    events.CGEventPostToPid(pid, press)
    try:
        if _point(ax, destination) != end:
            raise DesktopError("The drag destination moved. Look again.")
        slide = _event(events, events.kCGEventLeftMouseDragged, end, button, 0, 1)
        finish = _event(events, events.kCGEventLeftMouseUp, end, button, 0, 1)
        events.CGEventPostToPid(pid, slide)
        release = finish
    finally:
        events.CGEventPostToPid(pid, release)


def set_value(ax: AX, root: object, endpoint: Endpoint, text: str) -> None:
    element, node = endpoint()
    if (
        node.role not in {"AXTextArea", "AXTextField", "AXSearchField", "AXComboBox"}
        or attribute(ax, root, "AXFocusedUIElement") != element
    ):
        raise DesktopError("Set value requires a focused, editable text control.")
    if ax.AXUIElementSetAttributeValue(element, "AXValue", text) != 0:
        raise DesktopError("The Mac field did not confirm replacement. Look again.")
    if attribute(ax, element, "AXValue") != text:
        raise DesktopError("The Mac field did not retain the exact replacement. Look again.")
