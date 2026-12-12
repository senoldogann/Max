"""The context a changed line is printed with: the rule :mod:`maxd.desktop.view.diff` states.

Everything here is a pure function over a built view's nodes. :func:`index_of` reads
the view once; :func:`context_of` then answers per changed node in O(depth).
"""

from dataclasses import dataclass

from maxd.desktop.view.nodes import INTERACTIVE_ROLES, ViewNode

# Containers whose children are items a control acts on. Below one, the
# context is the item, not the innermost group inside it.
_CONTAINER_ROLES: frozenset[str] = frozenset(
    {"AXList", "AXTable", "AXOutline", "AXGrid", "AXBrowser"}
)
# The roles a focused control is typed into: the only controls that may be
# their own context when nothing encloses them.
_TEXT_ENTRY_ROLES: frozenset[str] = frozenset(
    {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}
)
# The bars a window carries above its content: when exactly one of them,
# counted together, sits directly in the window, that bar is taken to act on
# the window or its selection, not beside an item's data.
_BAR_ROLES: frozenset[str] = frozenset({"AXToolbar", "AXTabGroup"})


def _is_control(node: ViewNode) -> bool:
    """Whether a node can be acted on: an interactive role, or any element
    that supports ``AXPress`` (a pressable cell or group), since the
    desktop service acts on any issued ref whatever its role. It decides
    what a subtree holds; a pressable node that is not an interactive role
    acts beside data only when it holds no data (see :class:`ViewIndex`)."""
    return node.role in INTERACTIVE_ROLES or "AXPress" in node.actions


def shows_data(node: ViewNode) -> bool:
    """Whether a node shows data a control could act on: text the model
    reads that is not the name of something actable — a static text, any
    other non-control's value (a progress or level reading), or a
    text-entry control's typed value. A group's or a control's own label
    names it and is not data; a secure field's value is never read."""
    if node.role in INTERACTIVE_ROLES:
        return node.role in _TEXT_ENTRY_ROLES and bool(node.value)
    return bool(node.value) or (node.role == "AXStaticText" and bool(node.label))


@dataclass(frozen=True, slots=True)
class ViewIndex:
    """What the context rule needs, computed in one pass over the view.

    ``parents``: each node's parent in the built view, -1 at the top level.
    ``acting``: whether a node acts beside data — it has an interactive
    role, or it holds a control (an interactive role or ``AXPress``, itself
    included) and no data at any depth (a toolbar, an "Actions" group, a
    cell of buttons, a pressable "Delete" cell). A node that holds both
    data and controls is a unit of its own (another item, row or card):
    its controls act on its own data; so is a pressable node that is not
    an interactive role and holds data (an item, a row, a text, a group
    holding its text). A row is always a unit of its own, even one holding
    only a button (a sidebar's Refresh row), so a sidebar's action rows do
    not widen a change in a neighbouring row. Known limit: a record that
    spans two rows (its data in one, its Delete in the next, or an
    expanded outline row's detail row) keeps that Delete issued and not
    printed when the data changes (task 396). When exactly one toolbar or
    tab group, counted together, sits directly in the window (or at the
    top of an untitled one) after pruning, that bar does not act
    beside data either, whatever it holds: it is taken to act on the
    window or the selection.
    ``acting_children`` and ``children`` are indexed by parent + 1, so
    the top level has its own entry. Rescanning a subtree
    per changed line to ask what it held made the diff quadratic on a big
    group of moved lines (task 250 round 4)."""

    parents: tuple[int, ...]
    acting: tuple[bool, ...]
    acting_children: tuple[int, ...]
    children: tuple[tuple[int, ...], ...]


def index_of(nodes: tuple[ViewNode, ...]) -> ViewIndex:
    """The :class:`ViewIndex` of a view: parents on the way down, then
    what each subtree holds on the way back up (a parent always comes
    before its children), so O(n)."""
    parents: list[int] = []
    stack: list[int] = []
    for at, node in enumerate(nodes):
        del stack[node.indent :]
        parents.append(stack[-1] if stack else -1)
        stack.append(at)
    holds_control: list[bool] = [_is_control(node) for node in nodes]
    holds_data: list[bool] = [shows_data(node) for node in nodes]
    for at in range(len(nodes) - 1, -1, -1):
        parent: int = parents[at]
        if parent >= 0:
            holds_control[parent] = holds_control[parent] or holds_control[at]
            holds_data[parent] = holds_data[parent] or holds_data[at]
    bar: int = _window_bar(nodes, parents)
    acting: tuple[bool, ...] = tuple(
        at != bar
        and (
            node.role in INTERACTIVE_ROLES
            or (holds_control[at] and not holds_data[at] and node.role != "AXRow")
        )
        for at, node in enumerate(nodes)
    )
    acting_children: list[int] = [0] * (len(nodes) + 1)
    children: list[list[int]] = [[] for _ in range(len(nodes) + 1)]
    for at, parent in enumerate(parents):
        acting_children[parent + 1] += 1 if acting[at] else 0
        children[parent + 1].append(at)
    return ViewIndex(
        parents=tuple(parents),
        acting=acting,
        acting_children=tuple(acting_children),
        children=tuple(tuple(each) for each in children),
    )


def _window_bar(nodes: tuple[ViewNode, ...], parents: list[int]) -> int:
    """The window's own toolbar or tab group: the only one whose parent is
    the window (or the top level of an untitled window); -1 when there is
    none or more than one. Twenty items' toolbars pruned up to the window
    are not one bar; one item's toolbar that is the only bar at window
    level, such as a hover toolbar, is (a known limit, task 396)."""
    bars: tuple[int, ...] = tuple(
        at
        for at, node in enumerate(nodes)
        if node.role in _BAR_ROLES and (parents[at] == -1 or nodes[parents[at]].role == "AXWindow")
    )
    return bars[0] if len(bars) == 1 else -1


def _chain(index: ViewIndex, at: int) -> tuple[int, ...]:
    """A node and its emitted ancestors, outermost first."""
    chain: list[int] = []
    step: int = at
    while step != -1:
        chain.append(step)
        step = index.parents[step]
    chain.reverse()
    return tuple(chain)


def _candidate(nodes: tuple[ViewNode, ...], chain: tuple[int, ...]) -> int | None:
    """The position in ``chain`` of the first context a node offers,
    before the sibling rule widens it: its enclosing row; below a list,
    table, outline, grid or browser, the item just below that container
    (the container itself when the node sits directly in it); else the
    outermost group below the window — the window is skipped by its
    role, not by indent, so an untitled window (pruned, its groups at
    indent 0) still finds them; else the enclosing cell or column."""
    last: int = len(chain) - 1
    row: int | None = next(
        (pos for pos in range(last, -1, -1) if nodes[chain[pos]].role == "AXRow"), None
    )
    if row is not None:
        return row
    container_at: int | None = next(
        (pos for pos in range(last, -1, -1) if nodes[chain[pos]].role in _CONTAINER_ROLES),
        None,
    )
    if container_at is not None:
        return min(container_at + 1, last)
    group: int | None = next(
        (pos for pos in range(last + 1) if nodes[chain[pos]].role == "AXGroup"), None
    )
    if group is not None:
        return group
    return next(
        (pos for pos in range(last, -1, -1) if nodes[chain[pos]].role in {"AXCell", "AXColumn"}),
        None,
    )


def _beside_acting(index: ViewIndex, at: int) -> bool:
    """Whether a node has a sibling that acts beside data (see
    :class:`ViewIndex`) in the built view."""
    own: int = 1 if index.acting[at] else 0
    return index.acting_children[index.parents[at] + 1] - own > 0


def _widen(nodes: tuple[ViewNode, ...], index: ViewIndex, chain: tuple[int, ...], pos: int) -> int:
    """The accepted context for the candidate at ``chain[pos]``, as a
    node index; -1 for the whole view. A position is accepted when no
    node from it up to (not including) the outermost container above
    it — up to the top when there is none — has an acting sibling;
    otherwise the next position up is tried. One pass over the chain,
    so O(depth) per changed node."""
    first_container: int = next(
        (each for each in range(len(chain)) if nodes[chain[each]].role in _CONTAINER_ROLES),
        len(chain),
    )
    # beside[p]: how many of chain[0..p-1] sit beside an acting sibling.
    beside: list[int] = [0]
    for node in chain:
        beside.append(beside[-1] + (1 if _beside_acting(index, node) else 0))
    for each in range(pos, -1, -1):
        start: int = first_container + 1 if each > first_container else 0
        if beside[each + 1] - beside[start] == 0:
            return chain[each]
    return -1


def _typing(nodes: tuple[ViewNode, ...], index: ViewIndex, at: int) -> tuple[int, ...]:
    """The contexts of a focused text-entry control that nothing encloses.

    Its siblings are cut into units at each text-entry sibling: the
    field's unit runs from just after the text-entry sibling before it to
    just before the one after it. A field with no text-entry sibling is
    a unit of its own, not a repeated one (a chat composer beside Send, a
    note beside its formatting buttons): typing is the change, and it is
    printed alone. A field among other fields is printed with every
    acting sibling of its unit — when the field is one of a pruned list's
    reused items, that is the item's Delete; in a form of fields, the
    Submit after the last one."""
    siblings: tuple[int, ...] = index.children[index.parents[at] + 1]
    entries: tuple[int, ...] = tuple(
        pos for pos, each in enumerate(siblings) if nodes[each].role in _TEXT_ENTRY_ROLES
    )
    if len(entries) < 2:
        return (at,)
    own: int = entries.index(siblings.index(at))
    start: int = entries[own - 1] + 1 if own > 0 else 0
    end: int = entries[own + 1] if own + 1 < len(entries) else len(siblings)
    unit: tuple[int, ...] = tuple(
        each
        for each in siblings[start:end]
        if each != at and index.acting[each] and nodes[each].role not in _TEXT_ENTRY_ROLES
    )
    return (at, *unit)


def context_of(nodes: tuple[ViewNode, ...], index: ViewIndex, at: int) -> tuple[int, ...]:
    """The roots of the contexts a node sits in, each printed whole when
    the node changes; ``(-1,)`` for the whole view.

    The candidate from :func:`_candidate`, widened by :func:`_widen` until
    neither it nor any of its ancestors below the outermost enclosing
    container (below the window when there is none) has an acting
    sibling. When nothing encloses the node at all, the whole view,
    unless the node is a focused text-entry control: then the field and
    what acts on it (:func:`_typing`). A focused checkbox, button or row
    gets no such exception: clicking one moves focus to it, and when the
    list re-sorts under it the reused element shows another item.
    """
    chain: tuple[int, ...] = _chain(index, at)
    candidate: int | None = _candidate(nodes, chain)
    if candidate is not None:
        return (_widen(nodes, index, chain, candidate),)
    if nodes[at].focused and nodes[at].role in _TEXT_ENTRY_ROLES:
        return _typing(nodes, index, at)
    return (-1,)
