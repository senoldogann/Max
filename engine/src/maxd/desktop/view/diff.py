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
lines are printed. Lists and tables reuse item elements, so an item can come to show another
item's data while its controls keep their refs; printing the whole context puts the
controls in it beside the data they now act on. The refs actable after a diff are those it
prints and those issued before whose element is still there. The rule lives in
:mod:`maxd.desktop.view.context`:

- The candidate context is the enclosing row when there is one; below a list, table,
  outline, grid or browser, the item just below that container (the container itself when
  the changed line sits directly in it); with no such container, the outermost group below
  the window; then the enclosing cell or column.
- A control is an element with an interactive role or one that supports ``AXPress`` (a
  pressable cell). A node acts beside data when it has an interactive role, or when it holds
  a control and no data at any depth: a toolbar, an "Actions" group, a cell of buttons, a
  pressable "Delete" cell. Data is a static text, a non-control's value, or a text-entry
  control's typed value; a group's or a control's own label is not data. A node holding
  both data and controls does not act beside data (it is taken for another item, row or
  card), nor does a pressable node that is not an interactive role and holds data (an
  item, a row, a text, a group holding its text), nor a row, whatever it holds, so a
  sidebar's action rows do not widen a change in the row next to them. When exactly one
  toolbar or tab group, counted together, sits directly in the window after pruning (a bar
  nested deeper is not counted), that bar does not act beside data either, whatever it
  holds: it is taken to act on the window or the selection.
- A candidate is accepted only when neither it nor any of its ancestors below the
  outermost enclosing container (below the window when there is none) has a sibling that
  acts beside data in the built view; otherwise the context widens one level at a time, to
  the whole view at the top. Unlabelled item groups emit no line, so what remains of an
  item can sit beside its Delete in the built view, bare or in an "Actions" group or a
  toolbar, sometimes a level or two up; widening then puts that Delete inside the printed
  context, unless that toolbar is the window's only bar or that Delete is a pressable part
  that shows text (see the known limits). A table
  whose cells are its direct children (no rows) is covered the same way: a cell of buttons
  beside the changed cell widens the context to the table.
- When nothing encloses the changed line at all, the context is the whole view, except for
  a focused text-entry control (text field, text area, combo box, search field), the
  typing case. Its siblings are cut into units at each text-entry sibling. With no other
  text-entry sibling the field is a unit of its own and prints alone (a chat composer beside
  Send, a note beside its formatting buttons). Among other fields it prints with every
  sibling of its unit that acts beside data: a pruned to-do list's reused item prints its
  field with its Delete, a form's last field with its Submit. A focused checkbox, button or
  row gets no such exception; a re-sorted list reuses it for another item.

Known limits. Above the outermost container the rule stops, so any control beside the
outermost list, table or outline (a toolbar's Delete, a bare Delete, a Send) is carried
over when a row inside changes; such a control is taken to act on the selection or on the
whole window, not on a row, and the diff's marker says the selection is not shown. When
exactly one toolbar or tab group, counted together, sits directly in the window after
pruning, that bar is taken to act on the selection or the hovered item whatever it holds,
so a change beside it does not widen; an item's own toolbar that is the only bar at window
level, such as a hover toolbar, keeps its refs and is not printed. A focused field's typing
context looks only at the field's own siblings, not at its ancestors'. In four more shapes
a changed item's control keeps its ref and is not printed: a control wrapped together with
a label, badge or shortcut text (the wrapper shows text, so it does not act beside data);
a pressable part of an item that shows text: the item's own pressable text, a text button
such as a pressable static text "Delete", or a pressable group holding its own text (a
pressable node that shows text is data, so it does not act beside the changed text); a
record that spans two rows, and an
expanded outline row whose detail row holds the control (each row is a unit of its own); a
text field that is one item's editor in a list whose other items are plain text (the field
has no text-entry sibling, so it prints alone). Task 396 will withdraw such refs.
"""

from dataclasses import dataclass, replace

from maxd.desktop.view.context import ViewIndex, context_of, index_of
from maxd.desktop.view.nodes import DesktopView, ViewNode
from maxd.desktop.view.render import Line, render_lines

_MIN_DELTA_NODES: int = 12
_MAX_DELTA_LINES: int = 80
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
    index: ViewIndex = index_of(current.nodes)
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
        for root in context_of(current.nodes, index, at):
            print_context(root)
        if old is not None and before_lines.get(node.ref) == lines[at].text:
            notes[at] = _beyond_clip(old, node)
    present: set[int] = {node.ref for node in current.nodes}
    removed_refs: list[int] = [ref for ref in before if ref not in present]
    if removed_refs:
        # A line gone from a row that is still there changes that row as a
        # whole too: its remaining controls act beside different data now.
        before_index: ViewIndex = index_of(previous.nodes)
        current_at: dict[int, int] = {node.ref: at for at, node in enumerate(current.nodes)}
        for at, node in enumerate(previous.nodes):
            if node.ref in present:
                continue
            for context in context_of(previous.nodes, before_index, at):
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
