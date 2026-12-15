"""Serialise a view for the model: one line per element, fitted to the character budget.

Ported from Dot's ``desktop/render.py`` line rendering: ``[a12] button "Save" @120,340 60x24
disabled``, coordinates in model units (the centre first), labels and values clipped flat so
screen text cannot fake structure. When the view does not fit ``max_chars``, focused and
selected elements go first, then interactive ones, then text, then structure, and each run of
left-out lines becomes one ``... N more`` marker.
"""

import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from maxd.desktop.view.nodes import INTERACTIVE_ROLES, DesktopView, ViewNode

_LABEL_CHARS: int = 100
_VALUE_CHARS: int = 80
_TEXT_CHARS: int = 140
_MAX_INDENT: int = 12
_GAP_RESERVE: int = 300
_PRIORITIES: tuple[int, ...] = (0, 1, 2, 3)
_ROLE_NAMES: dict[str, str] = {
    "AXStaticText": "text",
    "AXTextField": "textfield",
    "AXTextArea": "textarea",
    "AXSearchField": "searchfield",
    "AXPopUpButton": "popup",
    "AXMenuButton": "menubutton",
    "AXRadioButton": "radio",
    "AXCheckBox": "checkbox",
    "AXTabGroup": "tabs",
    "AXScrollArea": "scrollarea",
    "AXMenuBarItem": "menubaritem",
    "AXMenuItem": "menuitem",
    "AXComboBox": "combobox",
    "AXDisclosureTriangle": "disclosure",
    "AXSplitGroup": "split",
    "AXIncrementor": "stepper",
    "AXProgressIndicator": "progress",
    "AXLevelIndicator": "level",
}
_STATE_ROLES: frozenset[str] = frozenset(
    {
        "AXCheckBox",
        "AXRadioButton",
        "AXSwitch",
        "AXDisclosureTriangle",
        "AXSlider",
        "AXIncrementor",
        "AXProgressIndicator",
        "AXLevelIndicator",
    }
)
_TEXT_ROLE: str = "AXStaticText"
_FIRST_CLASS_ROLES: frozenset[str] = frozenset({"AXWindow", "AXSheet"})


@dataclass(frozen=True, slots=True)
class Line:
    """One rendered element: its ref, the text of the line (indented) and how much it matters
    when space is short."""

    ref: int
    text: str
    priority: int


def _clip(text: str, limit: int) -> str:
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 3]}..."


def role_name(node: ViewNode) -> str:
    """The role as the model reads it: ``button``, ``textfield``, ``securefield``, ..."""
    if node.secure():
        return "securefield"
    return _ROLE_NAMES.get(node.role) or node.role.removeprefix("AX").lower()


def is_offscreen(node: ViewNode) -> bool:
    """Elements scrolled out of view are reported with a sliver of a frame, closed menus with
    no frame at all."""
    frame = node.frame
    return (
        frame is not None
        and frame.width > 0
        and frame.height > 0
        and min(frame.width, frame.height) <= 1
    )


def _geometry(node: ViewNode, scale: float) -> str:
    frame = node.frame
    if frame is None or frame.width <= 0 or frame.height <= 0:
        return ""
    center_x, center_y = frame.center()
    size: str = f"{round(frame.width * scale)}x{round(frame.height * scale)}"
    return f"@{round(center_x * scale)},{round(center_y * scale)} {size}"


def _label_and_value(node: ViewNode) -> tuple[str, str]:
    # A secure field's value is dropped when the view is built; blank it
    # here too, so no rendering or search can match on or print it even
    # from a view that somehow carries one (task 354).
    if node.secure():
        return _clip(node.label, _LABEL_CHARS), ""
    if node.role == _TEXT_ROLE:
        return _clip(node.value or node.label, _TEXT_CHARS), ""
    return _clip(node.label, _LABEL_CHARS), node.value


def _shown_value(node: ViewNode, value: str) -> str:
    """The value as the line prints it: a menu item's shortcut and a state role's value
    whole, any other value clipped."""
    if node.role == "AXMenuItem" or node.role in _STATE_ROLES:
        return value
    return _clip(value, _VALUE_CHARS)


def _value_part(node: ViewNode, value: str) -> str:
    if not value:
        return ""
    shown: str = _shown_value(node, value)
    if node.role == "AXMenuItem":
        return f"({shown})"
    if node.role in _STATE_ROLES:
        return f"={shown}"
    return f"='{shown}'"


def node_line(node: ViewNode, scale: float) -> str:
    """``[a12] button "Save" @120,340 60x24 disabled``: coordinates are model units, the
    centre first. A skeleton node adds what its region holds."""
    label, value = _label_and_value(node)
    parts: list[str] = [f"[a{node.ref}]", role_name(node)]
    if label:
        parts.append(f'"{label}"')
    shown_value: str = _value_part(node, value)
    if shown_value:
        parts.append(shown_value)
    if node.role != _TEXT_ROLE:
        geometry: str = _geometry(node, scale)
        if geometry:
            parts.append(geometry)
    flags: tuple[tuple[str, bool], ...] = (
        ("disabled", not node.enabled),
        ("focused", node.focused),
        ("offscreen", is_offscreen(node)),
    )
    parts.extend(name for name, active in flags if active)
    line: str = " ".join(parts)
    if node.holds is not None:
        line += f" - holds {node.holds}, {node.acting or 0} to act on"
    return line


def _priority(node: ViewNode) -> int:
    if node.focused or node.role in _FIRST_CLASS_ROLES:
        return 0
    if node.role in INTERACTIVE_ROLES:
        return 1
    return 2 if node.role == _TEXT_ROLE else 3


def render_lines(view: DesktopView) -> tuple[Line, ...]:
    """Every line of the view, unfitted: what diffs and searches work on."""
    return tuple(
        Line(
            ref=node.ref,
            text="  " * min(node.indent, _MAX_INDENT) + node_line(node, view.limits.scale),
            priority=_priority(node),
        )
        for node in view.nodes
    )


def lines_by_ref(lines: Sequence[Line]) -> dict[int, str]:
    return {line.ref: line.text for line in lines}


def _leading_space(text: str) -> str:
    return text[: len(text) - len(text.lstrip(" "))]


def fit_lines(lines: Sequence[Line], max_chars: int) -> tuple[str, int]:
    """The lines that fit ``max_chars`` in their original order, and how many were left out.
    The gap markers count against the budget too, so the room shrinks until the result fits."""
    if sum(len(line.text) + 1 for line in lines) <= max_chars:
        return "\n".join(line.text for line in lines), 0
    room: int = max_chars - _GAP_RESERVE
    while True:
        body, omitted = _fit_with_room(lines, room)
        if len(body) <= max_chars or room <= 0:
            return body, omitted
        room -= len(body) - max_chars + 1


def _fit_with_room(lines: Sequence[Line], room: int) -> tuple[str, int]:
    kept: list[bool] = [False] * len(lines)
    for priority in _PRIORITIES:
        for index, line in enumerate(lines):
            cost: int = len(line.text) + 1
            if line.priority == priority and cost <= room:
                kept[index] = True
                room -= cost
    out: list[str] = []
    gap: int = 0
    for line, shown in zip(lines, kept, strict=True):
        if not shown:
            gap += 1
            continue
        if gap > 0:
            out.append(f"{_leading_space(line.text)}... {gap} more")
            gap = 0
        out.append(line.text)
    if gap > 0:
        out.append(f"... {gap} more")
    return "\n".join(out), kept.count(False)


def render(view: DesktopView) -> str:
    """The view as the model reads it, fitted to ``view.limits.max_chars``."""
    body, _omitted = fit_lines(render_lines(view), view.limits.max_chars)
    return body


def _fold(text: str) -> str:
    """Case- and accent-folded text for search, so ``resume`` finds ``Résumé``."""
    decomposed: str = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _haystack(node: ViewNode, redact: Callable[[str], str]) -> str:
    """What a query is tested against: the role, label and value exactly as the line prints
    them (the value clipped like the line), after ``redact``. A hit can then never come from
    text the model is not shown: a filled secret the run's output redaction hides, or the
    part of a long value past the clip (task 354)."""
    label, value = _label_and_value(node)
    shown: str = _shown_value(node, value) if value else ""
    return _fold(redact(f"{role_name(node)} {label} {shown}"))


def search(
    view: DesktopView, query: str, limit: int, redact: Callable[[str], str]
) -> tuple[tuple[str, ...], int]:
    """Elements whose role, label or value contain every word of ``query`` (any case, accents
    ignored), each with the nearest named ancestor so identical buttons can be told apart;
    also the number of matches in all. At most ``limit`` lines are returned. ``redact`` is the
    run's secret redaction: the match runs on the redacted text, so the count is no oracle on
    a filled value the result itself hides."""
    words: list[str] = _fold(query).split()
    hits: list[str] = []
    total: int = 0
    ancestors: list[ViewNode] = []
    for node in view.nodes:
        del ancestors[node.indent :]
        haystack: str = _haystack(node, redact) if words else ""
        if words and all(word in haystack for word in words):
            total += 1
            if len(hits) < limit:
                context: ViewNode | None = next(
                    (a for a in reversed(ancestors) if a.label or (a.value and not a.secure())),
                    None,
                )
                where: str = (
                    f'   (in {role_name(context)} "{_clip(context.label or context.value, 60)}")'
                    if context
                    else ""
                )
                hits.append(node_line(node, view.limits.scale) + where)
        ancestors.append(node)
    return tuple(hits), total
