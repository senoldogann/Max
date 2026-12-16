"""Send only ref-checked input to an identified Mac process.

Accessibility attempts report whether they handled the step, so dispatch
can name the path. Event steps post through a :class:`Poster`: pid-targeted
events reach a background app, HID events take the owner's real pointer
and keyboard and are only for while the owner is away (task 609). The
poster is a type, never a boolean flag, so the two cannot be confused.
"""

import time
from collections.abc import Callable
from typing import Protocol

from maxd.desktop.ax import AX, attribute, set_timeout
from maxd.desktop.input import chord, text_chunks
from maxd.desktop.service import DesktopError
from maxd.desktop.stop_tap import MAX_INPUT_TAG
from maxd.desktop.view import AxNode


class Events(Protocol):
    kCGMouseButtonLeft: int
    kCGEventLeftMouseDown: int
    kCGEventLeftMouseUp: int
    kCGScrollEventUnitPixel: int
    kCGHIDEventTap: int
    kCGEventSourceUserData: int

    def CGEventSetIntegerValueField(self, event: object, field: int, value: int) -> None: ...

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
    def CGEventPost(self, tap: int, event: object) -> None: ...
    def CGEventCreate(self, source: None) -> object | None: ...
    def CGEventGetLocation(self, event: object) -> tuple[float, float]: ...
    def CGWarpMouseCursorPosition(self, point: tuple[float, float]) -> int: ...


class Poster(Protocol):
    """Where a made event goes: to one pid, or to the HID tap."""

    def post(self, pid: int, event: object) -> None: ...


def tag_max_event(events: Events, event: object) -> None:
    events.CGEventSetIntegerValueField(event, events.kCGEventSourceUserData, MAX_INPUT_TAG)


class PidPoster:
    """Events addressed to the target process; the app may stay behind."""

    def __init__(self, events: Events) -> None:
        self._events = events

    def post(self, pid: int, event: object) -> None:
        tag_max_event(self._events, event)
        self._events.CGEventPostToPid(pid, event)


class HidPoster:
    """Events on the HID tap: the owner's real pointer and keyboard.

    The target app must be in front, and dispatch only chooses this
    while the owner is away.
    """

    def __init__(self, events: Events, guard: Callable[[], None]) -> None:
        self._events = events
        self._guard = guard

    def _send(self, event: object) -> None:
        tag_max_event(self._events, event)
        self._events.CGEventPost(self._events.kCGHIDEventTap, event)

    def post(self, pid: int, event: object) -> None:
        self._guard()
        self._send(event)

    def pair(self, pid: int, down: object, up: object, clean: Callable[[], None]) -> None:
        self.post(pid, down)
        try:
            self._guard()
        except DesktopError:
            clean()
            self._send(up)
            raise
        self._send(up)


def pointer_location(events: Events) -> tuple[float, float] | None:
    """Where the owner's pointer is, or ``None`` when unreadable."""
    try:
        event = events.CGEventCreate(None)
        if event is None:
            return None
        x, y = events.CGEventGetLocation(event)
        return float(x), float(y)
    except Exception:
        return None


def warp_pointer(events: Events, point: tuple[float, float]) -> None:
    """Put the pointer back where it was after a real-pointer step."""
    events.CGWarpMouseCursorPosition(point)


_CANNOT_COMPLETE = -25204
_INVALID_ELEMENT = -25202
_GONE_WAIT_SECONDS = 1.0
_CLICKABLE_ROLES = {
    "AXButton", "AXLink", "AXCheckBox", "AXRadioButton",
    "AXTextField", "AXTextArea", "AXTab",
}  # fmt: skip
_TEXT_ROLES = {"AXTextArea", "AXTextField", "AXSearchField", "AXComboBox"}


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


def _pair(poster: Poster, pid: int, down: object, up: object, clean: Callable[[], None]) -> None:
    if isinstance(poster, HidPoster):
        poster.pair(pid, down, up, clean)
    else:
        poster.post(pid, down)
        poster.post(pid, up)


def _keys(
    events: Events,
    poster: Poster,
    pid: int,
    code: int,
    flags: int,
    text: tuple[int, str] | None,
) -> None:
    down = ready_event(events.CGEventCreateKeyboardEvent(None, code, True))
    up = ready_event(events.CGEventCreateKeyboardEvent(None, code, False))
    for event in (down, up):
        events.CGEventSetFlags(event, flags)
        if text is not None:
            events.CGEventKeyboardSetUnicodeString(event, *text)

    def clean_release() -> None:
        events.CGEventSetFlags(up, 0)
        if text is not None:
            events.CGEventKeyboardSetUnicodeString(up, 0, "")

    _pair(poster, pid, down, up, clean_release)


def chord_events(events: Events, poster: Poster, pid: int, key: str) -> None:
    """Post a key combination such as ``cmd+s`` through ``poster``."""
    code, flags = chord(key)
    _keys(events, poster, pid, code, flags, None)


def pointer_target(ax: AX, element: object, node: AxNode, scroll: bool) -> tuple[float, float]:
    """The node's centre, verified as the element at that point.

    The hit test is for the real and pid paths, whose events land on
    whatever is at the point; the background driver addresses the
    window itself and needs no such check.
    """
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


def frame_center(node: AxNode) -> tuple[float, float]:
    """The node's centre, for a background step addressed to its window."""
    frame = node.frame
    if frame is None or frame.width <= 0 or frame.height <= 0:
        raise DesktopError("This Mac control has no visible position.")
    return frame.center()


def require_clickable(node: AxNode) -> None:
    if node.role not in _CLICKABLE_ROLES:
        raise DesktopError("This Mac control does not support clicking.")


def attempt_ax_click(ax: AX, element: object, node: AxNode) -> bool:
    """Press through accessibility; ``True`` when AX handled the click,
    ``False`` when the control takes no press and events must do it."""
    if "AXPress" not in node.actions:
        return False
    result = ax.AXUIElementPerformAction(element, "AXPress")
    if result == 0:
        return True
    if result == _CANNOT_COMPLETE and _went_away(ax, element):
        # A press that closes its sheet or dialog outlasts the messaging
        # timeout; the button being gone afterwards confirms it.
        return True
    if result == -25206:  # AXError.actionUnsupported
        return False
    # A timeout may already have pressed it; never press twice.
    raise DesktopError(
        f"The Mac control did not confirm the press (AX error {result}). Look again."
    )


def click_events(events: Events, poster: Poster, pid: int, point: tuple[float, float]) -> None:
    def mouse(kind: int) -> object:
        return ready_event(
            events.CGEventCreateMouseEvent(None, kind, point, events.kCGMouseButtonLeft)
        )

    down, up = mouse(events.kCGEventLeftMouseDown), mouse(events.kCGEventLeftMouseUp)

    def clean_release() -> None:
        if (current := pointer_location(events)) is not None:
            events.CGEventSetLocation(up, current)

    _pair(poster, pid, down, up, clean_release)


def scroll_event(
    events: Events, poster: Poster, pid: int, point: tuple[float, float], delta: int
) -> None:
    event = ready_event(
        events.CGEventCreateScrollWheelEvent(None, events.kCGScrollEventUnitPixel, 1, delta)
    )
    events.CGEventSetLocation(event, point)
    poster.post(pid, event)


def require_focused(ax: AX, root: object, element: object) -> None:
    if attribute(ax, root, "AXFocusedUIElement") != element:
        raise DesktopError("Click or focus this Mac control before entering keys.")


def require_text_field(node: AxNode) -> None:
    if node.role not in _TEXT_ROLES:
        raise DesktopError("Type into a focused, editable text field.")


def attempt_ax_type(ax: AX, element: object, text: str, *, direct: bool = False) -> bool:
    """Insert through AXSelectedText; ``True`` when AX handled the type,
    ``False`` when the field does not implement it and events must do it.

    ``direct`` is a paste step: it needs the field itself and must never fall
    back to a keystroke or the clipboard, so an unsupported field is an error.
    """
    status = ax.AXUIElementSetAttributeValue(element, "AXSelectedText", text)
    if status == 0:
        return True
    if status in {-25205, -25208}:  # only unsupported attribute / not implemented
        if direct:
            raise DesktopError(
                "This Mac field does not support direct paste. No clipboard was used."
            )
        return False
    if direct:
        raise DesktopError("The Mac field did not confirm the paste. Look again.")
    raise DesktopError("The Mac field did not confirm text entry. Look again.")


def type_events(
    events: Events,
    poster: Poster,
    pid: int,
    ax: AX,
    root: object,
    element: object,
    text: str,
    guard: Callable[[], None] | None = None,
) -> None:
    """Type ``text`` as key events, checking focus between chunks.

    ``guard`` runs before each chunk too; the real-keyboard path uses
    it to stop when the front app is no longer the target.
    """
    if "\n" in text or "\t" in text:
        raise DesktopError("This field cannot insert multiline or tabbed text safely.")
    for chunk in text_chunks(text, 20):
        if guard is not None:
            guard()
        if attribute(ax, root, "AXFocusedUIElement") != element:
            raise DesktopError("The Mac focus changed while entering text. Look again.")
        _keys(events, poster, pid, 0, 0, chunk)
