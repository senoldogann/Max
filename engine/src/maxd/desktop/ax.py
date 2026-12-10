"""Bounded native accessibility reads and per-snapshot element ownership."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from math import isfinite
from time import monotonic
from typing import Protocol

from maxd.desktop.service import DesktopError
from maxd.desktop.view import SECURE_SUBROLE, AxNode, Frame

_TIMEOUT_SECONDS = 0.15
_WALK_SECONDS = 1.8
_MAX_DEPTH = 40
_MAX_NODES = 1500
_NO_VALUE_SUBROLES = frozenset({SECURE_SUBROLE, "AXSystemDialog"})
_CORE = (
    "AXRole",
    "AXSubrole",
    "AXTitle",
    "AXDescription",
    "AXEnabled",
    "AXFocused",
    "AXPosition",
    "AXSize",
)
_READABLE_VALUE_ROLES = {
    "AXTextField",
    "AXTextArea",
    "AXStaticText",
    "AXComboBox",
    "AXSearchField",
    "AXPopUpButton",
    "AXMenuButton",
    "AXCheckBox",
    "AXRadioButton",
    "AXSwitch",
    "AXSlider",
    "AXIncrementor",
    "AXProgressIndicator",
    "AXLevelIndicator",
    "AXDisclosureTriangle",
}


class AX(Protocol):
    kAXValueCGPointType: int
    kAXValueCGSizeType: int

    def AXIsProcessTrusted(self) -> bool: ...
    def AXUIElementCreateApplication(self, pid: int) -> object: ...
    def AXUIElementCreateSystemWide(self) -> object: ...
    def AXUIElementSetMessagingTimeout(self, element: object, timeout: float) -> int: ...
    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, out: None
    ) -> tuple[int, object]: ...
    def AXUIElementCopyMultipleAttributeValues(
        self, element: object, names: list[str], options: int, out: None
    ) -> tuple[int, Sequence[object] | None]: ...
    def AXUIElementCopyAttributeValues(
        self, element: object, name: str, start: int, count: int, out: None
    ) -> tuple[int, Sequence[object] | None]: ...
    def AXUIElementCopyActionNames(
        self, element: object, out: None
    ) -> tuple[int, Sequence[str] | None]: ...
    def AXUIElementCopyElementAtPosition(
        self, element: object, x: float, y: float, out: None
    ) -> tuple[int, object | None]: ...
    def AXValueGetType(self, raw: object) -> int: ...
    def AXValueGetValue(
        self, raw: object, kind: int, out: None
    ) -> tuple[bool, Sequence[float] | None]: ...
    def AXUIElementPerformAction(self, element: object, action: str) -> int: ...
    def AXUIElementSetAttributeValue(
        self, element: object, attribute: str, value: str | bool
    ) -> int: ...


def app_element(ax: AX, pid: int) -> object:
    element = ax.AXUIElementCreateApplication(pid)
    set_timeout(ax, element)
    return element


def set_timeout(ax: AX, element: object) -> None:
    if ax.AXUIElementSetMessagingTimeout(element, _TIMEOUT_SECONDS) != 0:
        raise DesktopError("Could not set a timeout for Mac accessibility.")


def attribute(ax: AX, element: object, name: str) -> object | None:
    status, value = ax.AXUIElementCopyAttributeValue(element, name, None)
    if status == -25211:
        raise DesktopError("Allow Accessibility access for Max in System Settings.")
    return value if status == 0 else None


def _text(raw: object) -> str:
    return raw if isinstance(raw, str) else ""


def _frame(ax: AX, position: object, size: object) -> Frame | None:
    point = _coordinates(ax, position, ax.kAXValueCGPointType)
    extent = _coordinates(ax, size, ax.kAXValueCGSizeType)
    return Frame(*point, *extent) if point is not None and extent is not None else None


def _coordinates(ax: AX, raw: object, kind: int) -> tuple[float, float] | None:
    if "AXValue" not in type(raw).__name__ or ax.AXValueGetType(raw) != kind:
        return None
    valid, pair = ax.AXValueGetValue(raw, kind, None)
    if valid and pair is not None and len(pair) == 2 and all(isfinite(x) for x in pair):
        return float(pair[0]), float(pair[1])
    return None


def read_node(ax: AX, element: object, key: int, include_value: bool) -> AxNode:
    code, values = ax.AXUIElementCopyMultipleAttributeValues(element, list(_CORE), 0, None)
    if code != 0 or values is None or len(values) != len(_CORE) or not _text(values[0]):
        raise DesktopError(
            "Allow Accessibility access for Max in System Settings."
            if code == -25211
            else "This Mac control no longer answers accessibility. Look again."
        )
    role, subrole, title, description, enabled, focused, position, size = values
    safe = _text(subrole) not in _NO_VALUE_SUBROLES
    raw = (
        attribute(ax, element, "AXValue")
        if include_value and safe and role in _READABLE_VALUE_ROLES
        else None
    )
    value = (
        raw
        if isinstance(raw, str)
        else float(raw)
        if isinstance(raw, (int, float)) and isfinite(raw)
        else None
    )
    code, actions = ax.AXUIElementCopyActionNames(element, None)
    return AxNode(
        role=_text(role),
        key=key,
        subrole=_text(subrole),
        title=_text(title),
        description=_text(description),
        enabled=bool(enabled) if isinstance(enabled, (int, bool)) else True,
        focused=bool(focused) if isinstance(focused, (int, bool)) else False,
        frame=_frame(ax, position, size),
        value=value,
        actions=tuple(actions) if code == 0 and actions else (),
    )


@dataclass(slots=True)
class Walk:
    ax: AX
    previous: dict[object, int]
    next_key: int
    deadline: float = field(default_factory=lambda: monotonic() + _WALK_SECONDS)
    keys: dict[object, int] = field(default_factory=dict)
    elements: dict[int, tuple[object, AxNode]] = field(default_factory=dict)
    truncated: bool = False

    def _children(self, element: object, role: str) -> Sequence[object]:
        limit = max(1, _MAX_NODES - len(self.keys) + 1)
        if role in {"AXTable", "AXOutline", "AXList", "AXBrowser"}:
            status, visible = self.ax.AXUIElementCopyAttributeValues(
                element, "AXVisibleChildren", 0, limit, None
            )
            if status == 0 and visible is not None:
                return visible
        status, children = self.ax.AXUIElementCopyAttributeValues(
            element, "AXChildren", 0, limit, None
        )
        return children if status == 0 and children is not None else ()

    def branch(self, element: object, depth: int) -> AxNode | None:
        if len(self.keys) >= _MAX_NODES or depth > _MAX_DEPTH or monotonic() >= self.deadline:
            self.truncated = True
            return None
        if element in self.keys:
            return None
        key = self.previous.get(element)
        if key is None:
            key = self.next_key
            self.next_key += 1
        self.keys[element] = key
        try:
            node = read_node(self.ax, element, key, True)
        except DesktopError:
            if depth == 0 or not self.ax.AXIsProcessTrusted():
                raise
            return None
        self.elements[key] = (element, node)
        if node.secure() or node.subrole == "AXSystemDialog":
            return node
        children: list[AxNode] = []
        for child in self._children(element, node.role):
            nested = self.branch(child, depth + 1)
            if nested is not None:
                children.append(nested)
            if self.truncated:
                break
        return replace(node, children=tuple(children))
