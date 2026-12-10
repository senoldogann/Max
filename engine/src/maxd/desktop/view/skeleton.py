"""The skeleton of a dense window: its regions, each with what it holds.

Ported from Dot's skeleton view (after vercel-labs/agent-desktop's): the elements down to
three levels that hold others, each with how many elements it holds and how many of them can
be acted on, so the model reads one region by its ref rather than the whole of a dense
window. Dot measured a Mail window at 692 characters of skeleton against 10,115 rendered in
full. The skeleton keeps the view's refs, so a ref read from it resolves in the full view.
"""

from dataclasses import replace

from maxd.desktop.view.nodes import INTERACTIVE_ROLES, DesktopView, ViewNode

_SKELETON_DEPTH: int = 3
# The items of a list or a table, and the controls: what a region holds, not a region of its own.
_NOT_REGIONS: frozenset[str] = frozenset(
    {"AXRow", "AXCell", "AXColumn", "AXStaticText", *INTERACTIVE_ROLES}
)


def skeleton(view: DesktopView) -> DesktopView:
    """The window's map: region nodes only, annotated with ``holds`` and ``acting`` counts.
    Render it with :func:`~maxd.desktop.view.render.render`."""
    nodes: tuple[ViewNode, ...] = view.nodes
    regions: list[ViewNode] = []
    for at, node in enumerate(nodes):
        if node.indent >= _SKELETON_DEPTH or node.role in _NOT_REGIONS:
            continue
        inside: list[ViewNode] = []
        for later in nodes[at + 1 :]:
            if later.indent <= node.indent:
                break
            inside.append(later)
        if not inside:
            continue
        acting: int = sum(1 for each in inside if each.role in INTERACTIVE_ROLES)
        regions.append(replace(node, holds=len(inside), acting=acting))
    return DesktopView(nodes=tuple(regions), truncated=view.truncated, limits=view.limits)
