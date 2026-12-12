"""Diffs between views and ref resolution.

A first look at a view is complete; a later look at the same view shows only the lines that
are new or different, so a follow-up snapshot after a click costs a few lines instead of the
whole window again. Refs are what tie the two looks together: an element that keeps its ref
and its line is unchanged, whatever moved around it.

Change detection compares the whole node, label and value unclipped, not the rendered line:
typing at the end of a long field changes nothing the clipped line shows, and the diff must
still say so. When a changed node's rendered line looks the same as before, the diff line
carries the new length and tail, so two identical-looking lines never appear.

A changed line also changes its context, which counts as changed as a whole and all its
lines are printed. Tables reuse row elements, so a row can come to show another item's
data while its controls keep their refs; printing the whole context puts every control in
it beside the data it now acts on, and a ref is carried over only when nothing in its
context changed. The candidate context is the enclosing row when there is one; below a
list, table, outline, grid or browser, the item just below that container (the container
itself when the changed line sits directly in it); with no such container, the outermost
group below the window; then the enclosing cell or column. A candidate is accepted only
when none of its siblings in the built view is a control; otherwise the context widens
one level at a time, to the whole view at the top. That sibling rule is what pruned
grouping needs: an unlabelled item group emits no line, so what remains of the item sits
beside its Delete in the built view, and widening puts the Delete inside the printed
context instead of carrying it over unseen — whether the changed data is text, a control
itself, or a group holding some other control (task 250 rounds 3 and 4). When nothing
encloses the changed line at all, the context is the whole view, except that a focused
control is its own context: typing into it is the change, beside whatever buttons the
window also holds.
"""

from dataclasses import dataclass, replace

from maxd.desktop.view.nodes import INTERACTIVE_ROLES, DesktopView, ViewNode
from maxd.desktop.view.render import Line, render_lines

_MIN_DELTA_NODES: int = 12
_MAX_DELTA_LINES: int = 80
# Containers whose children are items a control acts on. Below one, the
# context is the item, not the innermost group inside it.
_CONTAINER_ROLES: frozenset[str] = frozenset(
    {"AXList", "AXTable", "AXOutline", "AXGrid", "AXBrowser"}
)
_TAIL_CHARS: int = 24


@dataclass(frozen=True, slots=True)
class ViewDelta:
    """The difference between two renderings of the same view.

    ``changed`` is every line printed: the new and changed lines plus all the
    lines of each changed line's context. ``unchanged``
    counts the current lines not printed; ``removed`` the previous elements
    that are gone.
    """

    changed: tuple[Line, ...]
    unchanged: int
    removed: int


@dataclass(frozen=True, slots=True)
class _Index:
    """What the sibling rule needs, computed in one pass over the view:
    each node's parent in the built view (-1 at the top level) and, per
    parent, how many of its children are controls. ``control_children``
    is indexed by parent + 1, so the top level has its own count.
    Rescanning a subtree per changed line to ask what it held made the
    diff quadratic on a big group of moved lines (task 250 round 4)."""

    parents: tuple[int, ...]
    control_children: tuple[int, ...]


def _index(nodes: tuple[ViewNode, ...]) -> _Index:
    parents: list[int] = []
    control_children: list[int] = [0] * (len(nodes) + 1)
    stack: list[int] = []
    for at, node in enumerate(nodes):
        del stack[node.indent :]
        parent: int = stack[-1] if stack else -1
        parents.append(parent)
        if node.role in INTERACTIVE_ROLES:
            control_children[parent + 1] += 1
        stack.append(at)
    return _Index(parents=tuple(parents), control_children=tuple(control_children))


def _candidate(nodes: tuple[ViewNode, ...], index: _Index, at: int) -> int | None:
    """The first context a node offers, before the sibling rule widens
    it: its enclosing row; below a list, table, outline, grid or
    browser, the item just below that container (the container itself
    when the node sits directly in it); else the outermost group below
    the window — the window is skipped by its role, not by indent, so
    an untitled window (pruned, its groups at indent 0) still finds
    them; else the enclosing cell or column."""
    chain: list[int] = []
    step: int = at
    while step != -1:
        chain.append(step)
        step = index.parents[step]
    chain.reverse()
    row: int | None = next((each for each in reversed(chain) if nodes[each].role == "AXRow"), None)
    if row is not None:
        return row
    container_at: int | None = next(
        (
            pos
            for pos in range(len(chain) - 1, -1, -1)
            if nodes[chain[pos]].role in _CONTAINER_ROLES
        ),
        None,
    )
    if container_at is not None:
        return chain[min(container_at + 1, len(chain) - 1)]
    group: int | None = next((each for each in chain if nodes[each].role == "AXGroup"), None)
    if group is not None:
        return group
    return next(
        (each for each in reversed(chain) if nodes[each].role in {"AXCell", "AXColumn"}), None
    )


def _context(nodes: tuple[ViewNode, ...], index: _Index, at: int) -> int:
    """The index of the context a node sits in, printed whole when it
    changes; -1 for the whole view.

    The candidate from :func:`_candidate`, widened one level at a time
    while any of its siblings in the built view (the other children of
    its emitted parent; at the top level, the other top-level nodes)
    is a control: that control acts beside the changed data, so it
    belongs inside the printed context, never carried over unseen.
    At the top the context is the whole view (-1), so the diff falls
    back to a full view. When nothing encloses the node at all, the
    whole view too, unless the node is a focused control — typing
    into it is the change the model must see, and that exception is
    for the focused case only.
    """
    candidate: int | None = _candidate(nodes, index, at)
    if candidate is None:
        focused_control: bool = nodes[at].focused and nodes[at].role in INTERACTIVE_ROLES
        return at if focused_control else -1
    while candidate != -1:
        parent: int = index.parents[candidate]
        own: int = 1 if nodes[candidate].role in INTERACTIVE_ROLES else 0
        if index.control_children[parent + 1] - own == 0:
            return candidate
        candidate = parent
    return -1


def subtree_range(nodes: tuple[ViewNode, ...], root: int) -> range:
    """The indices of ``root`` and everything under it."""
    end: int = root + 1
    while end < len(nodes) and nodes[end].indent > nodes[root].indent:
        end += 1
    return range(root, end)


def _same(before: ViewNode, after: ViewNode) -> bool:
    """Whether two reads of one element are the same in everything the model
    is shown, compared unclipped: role, label, value, state and place."""
    return (
        before.role == after.role
        and before.subrole == after.subrole
        and before.label == after.label
        and before.value == after.value
        and before.enabled == after.enabled
        and before.focused == after.focused
        and before.frame == after.frame
        and before.indent == after.indent
    )


def _beyond_clip(before: ViewNode, after: ViewNode) -> str:
    """How a change the clipped line cannot show is said on the diff line:
    the new length and tail of the value (or label) that changed."""
    for name, old, new in (
        ("value", before.value, after.value),
        ("label", before.label, after.label),
    ):
        if old != new:
            tail: str = new[-_TAIL_CHARS:]
            return f' ({name} changed: now {len(new)} chars, ends "...{tail}")'
    return " (changed beyond what the line shows)"


def delta(previous: DesktopView, current: DesktopView) -> ViewDelta:
    """Lines of ``current`` that are new or differ from ``previous`` (by ref),
    each with its whole context, plus how many elements
    of ``previous`` are gone."""
    before: dict[int, ViewNode] = {node.ref: node for node in previous.nodes}
    before_lines: dict[int, str] = {line.ref: line.text for line in render_lines(previous)}
    lines: tuple[Line, ...] = render_lines(current)
    index: _Index = _index(current.nodes)
    printed: set[int] = set()
    # Each context subtree is built once, however many changed lines sit
    # in it: rebuilding the whole list per changed node made the diff
    # quadratic on a scrolled list (task 250 round 3).
    contexts: set[int] = set()

    def print_context(root: int) -> None:
        if root not in contexts:
            contexts.add(root)
            if root < 0:
                printed.update(range(len(current.nodes)))
            else:
                printed.update(subtree_range(current.nodes, root))

    notes: dict[int, str] = {}
    for at, node in enumerate(current.nodes):
        old: ViewNode | None = before.get(node.ref)
        if old is not None and _same(old, node):
            continue
        print_context(_context(current.nodes, index, at))
        if old is not None and before_lines.get(node.ref) == lines[at].text:
            notes[at] = _beyond_clip(old, node)
    present: set[int] = {node.ref for node in current.nodes}
    removed_refs: list[int] = [ref for ref in before if ref not in present]
    if removed_refs:
        # A line gone from a row that is still there changes that row as a
        # whole too: its remaining controls act beside different data now.
        before_index: _Index = _index(previous.nodes)
        current_at: dict[int, int] = {node.ref: at for at, node in enumerate(current.nodes)}
        for at, node in enumerate(previous.nodes):
            if node.ref in present:
                continue
            context: int = _context(previous.nodes, before_index, at)
            if context < 0:
                print_context(-1)
            elif (context_ref := previous.nodes[context].ref) in current_at:
                print_context(current_at[context_ref])
    changed: tuple[Line, ...] = tuple(
        replace(lines[at], text=lines[at].text + notes.get(at, "")) for at in sorted(printed)
    )
    return ViewDelta(
        changed=changed,
        unchanged=len(lines) - len(changed),
        removed=len(removed_refs),
    )


def prefers_delta(view_delta: ViewDelta, current: DesktopView) -> bool:
    """Whether a delta is worth showing instead of the whole view: the view is big enough and
    the delta clearly smaller than the whole (Dot's rule)."""
    total: int = len(view_delta.changed) + view_delta.unchanged
    return (
        total >= _MIN_DELTA_NODES
        and view_delta.unchanged > 0
        and len(view_delta.changed) * 2 <= total
        and len(view_delta.changed) <= _MAX_DELTA_LINES
        and not current.truncated
    )


def diff(previous: DesktopView, current: DesktopView) -> str:
    """What changed between two views of the same window, as the model reads it: the new or
    changed lines in reading order, then how many elements are gone. Empty when nothing
    changed. The caller decides with :func:`prefers_delta` whether this replaces a full
    render."""
    view_delta: ViewDelta = delta(previous, current)
    lines: list[str] = [line.text for line in view_delta.changed]
    if view_delta.removed:
        lines.append(f"... {view_delta.removed} gone")
    return "\n".join(lines)


def resolve_ref(view: DesktopView, ref: int | str) -> ViewNode | None:
    """The node a ref names in ``view``: ``12``, ``"12"`` and ``"a12"`` all name ``a12``.
    ``None`` when the view has no such ref (it was pruned, or the view is newer than the
    ref)."""
    wanted: int | None = _parse_ref(ref)
    if wanted is None:
        return None
    return next((node for node in view.nodes if node.ref == wanted), None)


def _parse_ref(ref: int | str) -> int | None:
    if isinstance(ref, int):
        return ref
    text: str = ref.strip().removeprefix("a").removeprefix("A")
    return int(text) if text.isdigit() else None
