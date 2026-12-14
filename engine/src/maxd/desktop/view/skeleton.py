"""The skeleton of a dense window: its regions, each with what it holds.

Ported from Dot's skeleton view (after vercel-labs/agent-desktop's): the elements down to
three levels that hold others, each with how many elements it holds and how many of them can
be acted on, so the model reads one region by its ref rather than the whole of a dense
window. Dot measured a Mail window at 692 characters of skeleton against 10,115 rendered in
full. The skeleton keeps the view's refs, so a ref read from it resolves in the full view.

A container that holds nearly all of its parent (a web app's window, its one group and its
web area) is the same region drawn again: it shows, but it does not use up one of the three
levels, so the skeleton of an Electron window reaches the regions inside its web area
instead of stopping at the wrappers (found by the owner on 2026-12-14 with T3 Code).
"""

from dataclasses import replace

from maxd.desktop.view.nodes import INTERACTIVE_ROLES, DesktopView, ViewNode

_SKELETON_DEPTH: int = 3
#: A child holding at least this share of its parent's elements wraps the same region.
_WRAPPER_SHARE: float = 0.9
# The items of a list or a table, and the controls: what a region holds, not a region of its own.
_NOT_REGIONS: frozenset[str] = frozenset(
    {"AXRow", "AXCell", "AXColumn", "AXStaticText", *INTERACTIVE_ROLES}
)


def skeleton(view: DesktopView) -> DesktopView:
    """The window's map: region nodes only, annotated with ``holds`` and ``acting`` counts.
    Render it with :func:`~maxd.desktop.view.render.render`."""
    nodes: tuple[ViewNode, ...] = view.nodes
    insides: list[tuple[ViewNode, ...]] = [_inside(nodes, at) for at in range(len(nodes))]
    levels: list[int] = _levels(nodes, insides)
    regions: list[ViewNode] = []
    for at, node in enumerate(nodes):
        inside: tuple[ViewNode, ...] = insides[at]
        if levels[at] >= _SKELETON_DEPTH or node.role in _NOT_REGIONS or not inside:
            continue
        acting: int = sum(1 for each in inside if each.role in INTERACTIVE_ROLES)
        regions.append(replace(node, holds=len(inside), acting=acting))
    return DesktopView(tuple(regions), view.truncated, view.limits, view.scopes)


def _inside(nodes: tuple[ViewNode, ...], at: int) -> tuple[ViewNode, ...]:
    """The nodes under ``nodes[at]``: the deeper-indented ones before its next sibling."""
    inside: list[ViewNode] = []
    for later in nodes[at + 1 :]:
        if later.indent <= nodes[at].indent:
            break
        inside.append(later)
    return tuple(inside)


def _levels(nodes: tuple[ViewNode, ...], insides: list[tuple[ViewNode, ...]]) -> list[int]:
    """Each node's skeleton level: its parent's, plus one unless it wraps nearly all of it."""
    levels: list[int] = []
    parents: list[int] = []
    for at, node in enumerate(nodes):
        while parents and nodes[parents[-1]].indent >= node.indent:
            parents.pop()
        if not parents:
            levels.append(0)
        else:
            parent: int = parents[-1]
            wraps: bool = len(insides[at]) + 1 >= _WRAPPER_SHARE * len(insides[parent])
            levels.append(levels[parent] if wraps else levels[parent] + 1)
        parents.append(at)
    return levels
