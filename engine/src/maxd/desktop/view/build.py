"""Build a view from an accessibility tree: the bounded walk and its pruning rules.

Ported from Dot's ``desktop/ax.py`` walk, with the ``AXUIElement`` reads left behind: the
adapter hands over the whole tree as :class:`AxNode` values (for a virtual list, the visible
children, as Dot read ``AXVisibleChildren``), and this module decides what the model is shown.
A subtree that is clipped away, empty or decorative is skipped whole; passthrough containers
emit no line of their own but their children keep the parent's indent.
"""

from dataclasses import dataclass
from hashlib import blake2b
from types import MappingProxyType

from maxd.desktop.view.nodes import (
    INTERACTIVE_ROLES,
    AxNode,
    DesktopView,
    RefTable,
    ViewLimits,
    ViewNode,
)
from maxd.desktop.view.scopes import CONTAINER_ROLES, ScopeSurvey

_TEXT_ROLES: frozenset[str] = frozenset(
    {
        "AXTextField",
        "AXTextArea",
        "AXComboBox",
        "AXSearchField",
        "AXStaticText",
        "AXPopUpButton",
        "AXMenuButton",
    }
)
_TOGGLE_NAMES: dict[str, tuple[str, str, str]] = {
    "AXCheckBox": ("off", "on", "mixed"),
    "AXRadioButton": ("off", "on", "mixed"),
    "AXSwitch": ("off", "on", "mixed"),
    "AXDisclosureTriangle": ("collapsed", "expanded", "mixed"),
}
_NUMBER_ROLES: frozenset[str] = frozenset(
    {"AXSlider", "AXIncrementor", "AXProgressIndicator", "AXLevelIndicator"}
)
_PASSTHROUGH_ROLES: frozenset[str] = frozenset(
    {
        "AXGroup",
        "AXSplitGroup",
        "AXScrollArea",
        "AXLayoutArea",
        "AXLayoutItem",
        "AXUnknown",
        "AXGenericElement",
    }
)
_DECORATIVE_ROLES: frozenset[str] = frozenset(
    {"AXImage", "AXSplitter", "AXHandle", "AXRuler", "AXWindow", "AXApplication"}
)
_PRUNED_ROLES: frozenset[str] = frozenset(
    {"AXScrollBar", "AXValueIndicator", "AXGrowArea", "AXMatte"}
)
# Menus, popovers and sheets float outside the window's clip and are never clipped away.
_FREE_ROLES: frozenset[str] = frozenset(
    {"AXMenu", "AXMenuItem", "AXPopover", "AXSheet", "AXDrawer"}
)
_LARGE_TEXT_CHARS: int = 4000
_INVISIBLE: dict[int, None] = {
    code: None
    for code in (
        0x200B,
        0x200E,
        0x200F,
        0x2028,
        0x2029,
        0x202A,
        0x202B,
        0x202C,
        0x202D,
        0x202E,
        0x2066,
        0x2067,
        0x2068,
        0x2069,
        0xFEFF,
    )
}  # zero-width space, separators, bidi marks and the byte order mark show up in many labels
_SUBROLE_LABELS: dict[str, str] = {
    "AXCloseButton": "close window",
    "AXMinimizeButton": "minimize window",
    "AXZoomButton": "zoom window",
    "AXFullScreenButton": "full screen",
}


@dataclass(frozen=True, slots=True)
class _Pending:
    node: AxNode
    depth: int
    indent: int
    strict: bool
    parent: int | None
    scope: int | None


def clean(text: str) -> str:
    """One flat line: invisible marks dropped, whitespace folded, so screen text cannot fake
    structure lines in the rendered view."""
    return " ".join(text.translate(_INVISIBLE).split())


def label_of(node: AxNode) -> str:
    """What the element is called: its title, else its description, else what its subrole
    means (the window buttons have no title)."""
    return clean(node.title) or clean(node.description) or _SUBROLE_LABELS.get(node.subrole, "")


def _toggle_value(node: AxNode) -> str:
    names: tuple[str, str, str] = _TOGGLE_NAMES[node.role]
    if isinstance(node.value, str):
        return clean(node.value) if clean(node.value) in names else ""
    if isinstance(node.value, float) and 0 <= int(node.value) <= 2:
        return names[int(node.value)]
    return ""


def value_of(node: AxNode) -> str:
    """The value the model reads, by role: a toggle's state word, a number, a field's text,
    a menu item's mark and shortcut as the adapter composed them. The text is carried whole:
    rendering clips it for display, and a diff compares it unclipped, so typing at the end
    of a long field is a change. A secure field's value is never read into a view, and a
    huge text value is counted, not carried, whatever text role holds it."""
    if node.secure():
        return ""
    if node.role in _TOGGLE_NAMES:
        return _toggle_value(node)
    if node.role in _NUMBER_ROLES:
        return f"{node.value:g}" if isinstance(node.value, float) else ""
    if node.role == "AXMenuItem":
        return clean(node.value) if isinstance(node.value, str) else ""
    if node.role not in _TEXT_ROLES or not isinstance(node.value, str):
        return ""
    if len(node.value) > _LARGE_TEXT_CHARS:
        return f"<{len(node.value)} chars>"
    return clean(node.value)


def _scope_value(node: AxNode, value: str) -> str | bytes:
    # The native adapter omits both secure-field and protected-dialog values.
    if node.secure() or node.subrole == "AXSystemDialog":
        return ""
    raw = node.value
    if node.role in _TEXT_ROLES and isinstance(raw, str) and len(raw) > _LARGE_TEXT_CHARS:
        # Keep the display count-only, but detect edits even when the length is unchanged.
        return blake2b(raw.encode("utf-8", errors="surrogatepass"), digest_size=16).digest()
    return value


def _emits(node: AxNode, label: str, value: str) -> bool:
    if node.role == "AXMenuItem" and not label:  # separators
        return False
    if node.role in INTERACTIVE_ROLES or label or value:
        return True
    return node.role not in _PASSTHROUGH_ROLES and node.role not in _DECORATIVE_ROLES


def _outside(node: AxNode, strict: bool, limits: ViewLimits) -> bool:
    if node.role in _PRUNED_ROLES:
        return True
    if not strict or node.role in _FREE_ROLES or node.frame is None:
        return False
    if node.frame.width <= 0 or node.frame.height <= 0:
        return True
    return limits.clip is not None and not node.frame.intersects(limits.clip)


def _view_node(node: AxNode, ref: int, indent: int, label: str, value: str) -> ViewNode:
    return ViewNode(
        ref=ref,
        key=node.key,
        role=node.role or "AXUnknown",
        subrole=node.subrole,
        label=label,
        value="" if value == label else value,
        frame=node.frame,
        enabled=node.enabled,
        focused=node.focused,
        indent=indent,
        actions=node.actions,
    )


def build_view(root: AxNode, limits: ViewLimits, refs: RefTable) -> tuple[DesktopView, RefTable]:
    """Walk ``root`` in reading order under ``limits``; return the view and the ref table.

    Refs are stable per element key: an element already in ``refs`` keeps its ref wherever
    it now sits in the tree, and a new element takes the table's next free ref, so inserting
    a row above others shifts nothing and a diff lists only what really changed. Only
    emitted nodes are tabled. The returned table keeps every entry it was given, so refs
    are never reused within a conversation. An element reached twice (a cycle or a shared
    child, the same key) is walked once. The walk stops at ``max_nodes`` emitted nodes
    (``truncated``) and does not descend past ``max_depth``.
    """
    nodes: list[ViewNode] = []
    seen: dict[int, int | None] = {}
    survey = ScopeSurvey()
    truncated: bool = False
    by_key: dict[int, int] = dict(refs.by_key)
    next_ref: int = refs.next_ref
    stack: list[_Pending] = [_Pending(root, 0, 0, True, None, None)]
    while stack:
        if len(nodes) >= limits.max_nodes:
            truncated = True
            break
        pending: _Pending = stack.pop()
        node: AxNode = pending.node
        if node.key in seen:
            survey.incomplete(seen[node.key])
            survey.incomplete(pending.scope)
            continue
        if _outside(node, pending.strict, limits):
            continue
        label: str = label_of(node)
        value: str = value_of(node)
        scope = survey.observe(
            node,
            pending.parent,
            pending.scope,
            label,
            _scope_value(node, value)
            if pending.scope is not None or node.role in CONTAINER_ROLES
            else value,
        )
        seen[node.key] = scope
        indent: int = pending.indent
        if _emits(node, label, value):
            ref: int | None = by_key.get(node.key)
            if ref is None:
                ref = next_ref
                by_key[node.key] = ref
                next_ref += 1
            survey.observe_ref(ref, scope)
            nodes.append(_view_node(node, ref, indent, label, value))
            indent += 1
        if pending.depth < limits.max_depth:
            strict: bool = pending.strict and node.role not in _FREE_ROLES
            stack.extend(
                _Pending(child, pending.depth + 1, indent, strict, node.key, scope)
                for child in reversed(node.children)
            )
        elif node.children:
            survey.incomplete(scope)
    view = DesktopView(tuple(nodes), truncated, limits, survey.finish())
    return view, RefTable(by_key=MappingProxyType(by_key), next_ref=next_ref)
