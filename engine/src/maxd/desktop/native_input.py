"""Send only ref-checked input to an identified Mac process."""

import time
from typing import Protocol

from maxd.desktop.ax import AX, attribute, set_timeout
from maxd.desktop.input import Step, chord, text_chunks
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode


class Events(Protocol):
    kCGMouseButtonLeft: int
    kCGEventLeftMouseDown: int
    kCGEventLeftMouseUp: int
    kCGScrollEventUnitPixel: int

    def CGEventCreateKeyboardEvent(
        self, source: None, keycode: int, down: bool
    ) -> object | None: ...
    def CGEventSetFlags(self, event: object, flags: int) -> None: ...
    def CGEventKeyboardSetUnicodeString(self, event: object, size: int, text: str) -> None: ...
    def CGEventCreateMouseEvent(
        self, source: None, kind: int, point: tuple[float, float], button: int
    ) -> object | None: ...
    def CGEventCreateScrollWheelEvent(
        self, source: None, unit: int, count: int, delta: int
    ) -> object | None: ...
    def CGEventSetLocation(self, event: object, point: tuple[float, float]) -> None: ...
    def CGEventPostToPid(self, pid: int, event: object) -> None: ...


_CANNOT_COMPLETE = -25204
_INVALID_ELEMENT = -25202
_GONE_WAIT_SECONDS = 1.0


def _went_away(ax: AX, element: object) -> bool:
    """Whether ``element`` stops existing within a second, as a closed dialog's button does."""
    deadline = time.monotonic() + _GONE_WAIT_SECONDS
    while time.monotonic() < deadline:
        status, _ = ax.AXUIElementCopyAttributeValue(element, "AXRole", None)
        if status == _INVALID_ELEMENT:
            return True
        time.sleep(0.05)
    return False


def ready_event(event: object | None) -> object:
    if event is None:
        raise DesktopError("Could not make a Mac input event.")
    return event


def _keys(events: Events, pid: int, code: int, flags: int, text: tuple[int, str] | None) -> None:
    for down in (True, False):
        event = ready_event(events.CGEventCreateKeyboardEvent(None, code, down))
        events.CGEventSetFlags(event, flags)
        if text is not None:
            events.CGEventKeyboardSetUnicodeString(event, *text)
        events.CGEventPostToPid(pid, event)


def send_chord(events: Events, pid: int, key: str) -> None:
    """Post a key combination such as ``cmd+s`` to the app with ``pid``."""
    code, flags = chord(key)
    _keys(events, pid, code, flags, None)


def pointer_target(ax: AX, element: object, node: AxNode, scroll: bool) -> tuple[float, float]:
    frame = node.frame
    if frame is None or frame.width <= 0 or frame.height <= 0:
        raise DesktopError("This Mac control has no visible position.")
    x, y = frame.center()
    system = ax.AXUIElementCreateSystemWide()
    set_timeout(ax, system)
    status, hit = ax.AXUIElementCopyElementAtPosition(system, x, y, None)
    if status != 0:
        raise DesktopError("The Mac control could not be verified at its position.")
    for _ in range(10):
        if hit is None:
            break
        if hit == element:
            return x, y
        if not scroll:
            break
        hit = attribute(ax, hit, "AXParent")
    raise DesktopError("The Mac control moved or is covered. Look again.")


def click(ax: AX, events: Events, pid: int, element: object, node: AxNode) -> None:
    if "AXPress" in node.actions:
        result = ax.AXUIElementPerformAction(element, "AXPress")
        if result == 0:
            return
        if result == _CANNOT_COMPLETE and _went_away(ax, element):
            # A press that closes its sheet or dialog outlasts the messaging
            # timeout; the button being gone afterwards confirms it.
            return
        if result != -25206:  # AXError.actionUnsupported. A timeout may already have pressed it.
            raise DesktopError(
                f"The Mac control did not confirm the press (AX error {result}). Look again."
            )
    if node.role not in {
        "AXButton",
        "AXLink",
        "AXCheckBox",
        "AXRadioButton",
        "AXTextField",
        "AXTextArea",
        "AXTab",
    }:
        raise DesktopError("This Mac control does not support clicking.")
    point = pointer_target(ax, element, node, False)
    for kind in (events.kCGEventLeftMouseDown, events.kCGEventLeftMouseUp):
        event = ready_event(
            events.CGEventCreateMouseEvent(None, kind, point, events.kCGMouseButtonLeft)
        )
        events.CGEventPostToPid(pid, event)


def scroll(ax: AX, events: Events, pid: int, element: object, node: AxNode, delta: int) -> None:
    point = pointer_target(ax, element, node, True)
    event = ready_event(
        events.CGEventCreateScrollWheelEvent(None, events.kCGScrollEventUnitPixel, 1, delta)
    )
    events.CGEventSetLocation(event, point)
    events.CGEventPostToPid(pid, event)


def keyboard(
    ax: AX, events: Events, pid: int, root: object, element: object, node: AxNode, step: Step
) -> None:
    if attribute(ax, root, "AXFocusedUIElement") != element:
        raise DesktopError("Click or focus this Mac control before entering keys.")
    if step.action == "press" and step.key is not None:
        code, flags = chord(step.key)
        _keys(events, pid, code, flags, None)
        return
    if step.text is None or node.role not in {
        "AXTextArea",
        "AXTextField",
        "AXSearchField",
        "AXComboBox",
    }:
        raise DesktopError("Type into a focused, editable text field.")
    status = ax.AXUIElementSetAttributeValue(element, "AXSelectedText", step.text)
    if status == 0:
        return
    if step.action == "paste":
        if status in {-25205, -25208}:
            raise DesktopError(
                "This Mac field does not support direct paste. No clipboard was used."
            )
        raise DesktopError("The Mac field did not confirm the paste. Look again.")
    if status not in {-25205, -25208}:  # only unsupported attribute / not implemented
        raise DesktopError("The Mac field did not confirm text entry. Look again.")
    if "\n" in step.text or "\t" in step.text:
        raise DesktopError("This field cannot insert multiline or tabbed text safely.")
    for chunk in text_chunks(step.text, 20):
        if attribute(ax, root, "AXFocusedUIElement") != element:
            raise DesktopError("The Mac focus changed while entering text. Look again.")
        _keys(events, pid, 0, 0, chunk)
