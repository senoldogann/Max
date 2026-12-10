"""Diffs between views and ref resolution.

A first look at a view is complete; a later look at the same view shows only the lines that
are new or different, so a follow-up snapshot after a click costs a few lines instead of the
whole window again. Refs are what tie the two looks together: an element that keeps its ref
and its line is unchanged, whatever moved around it.
"""

from dataclasses import dataclass

from maxd.desktop.view.nodes import DesktopView, ViewNode
from maxd.desktop.view.render import Line, lines_by_ref, render_lines

_MIN_DELTA_NODES: int = 12
_MAX_DELTA_LINES: int = 80


@dataclass(frozen=True, slots=True)
class ViewDelta:
    """The difference between two renderings of the same view."""

    changed: tuple[Line, ...]
    unchanged: int
    removed: int


def delta(previous: DesktopView, current: DesktopView) -> ViewDelta:
    """Lines of ``current`` that are new or differ from ``previous`` (by ref), plus how many
    elements of ``previous`` are gone."""
    before: dict[int, str] = lines_by_ref(render_lines(previous))
    lines: tuple[Line, ...] = render_lines(current)
    changed: tuple[Line, ...] = tuple(line for line in lines if before.get(line.ref) != line.text)
    present: set[int] = {line.ref for line in lines}
    return ViewDelta(
        changed=changed,
        unchanged=len(lines) - len(changed),
        removed=sum(1 for ref in before if ref not in present),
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
