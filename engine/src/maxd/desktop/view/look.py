"""How one look is presented: full view, skeleton, diff, or an expanded region.

Pure functions over built views, so the service only keeps the previous look
and the refs it issued. A dense window is presented as its skeleton (the
regions and what they hold) and a region is read by expanding its ref; a
repeat look at the same window is presented as a diff when the existing
:func:`~maxd.desktop.view.diff.prefers_delta` rule says the diff is clearly
smaller. Refs a presentation shows become actable; a diff also keeps the
previously issued refs whose lines are unchanged, so the model can still act
on what it saw before without looking again.
"""

import re
from dataclasses import dataclass, replace
from typing import Literal

from maxd.desktop.view.diff import ViewDelta, delta, prefers_delta
from maxd.desktop.view.nodes import DesktopView, ViewNode
from maxd.desktop.view.render import fit_lines, render, render_lines
from maxd.desktop.view.skeleton import skeleton

#: Above this many nodes a window is dense and gets a skeleton instead of the
#: full view. A rendered line runs about 34 characters on a mail-like window
#: (195 nodes rendered to 6,147 characters, 230 to 7,282), so 250 nodes is
#: where the full view reaches the 8,500-character look budget and fitting
#: starts dropping lines; below it the full view normally fits whole.
DENSE_NODES: int = 250
#: A skeleton must cut the line count by at least this much to be worth the
#: extra expand round trip; a flat window of groups each holding one control
#: is read better as the fitted full view, which prioritises the controls.
_SKELETON_CUT: int = 4
#: Room left inside the character budget for the marker line a skeleton,
#: diff or expansion carries, so the whole presentation stays in budget.
_MARKER_CHARS: int = 200

_REF_LINE: re.Pattern[str] = re.compile(r"^\s*\[(a[0-9]+)\]", re.MULTILINE)

Kind = Literal["full", "skeleton", "diff", "expanded"]


@dataclass(frozen=True, slots=True)
class Presentation:
    """What one look shows, and which refs it makes actable and expandable."""

    kind: Kind
    text: str
    issued: frozenset[str]
    expandable: frozenset[str]


def _refs_in(text: str) -> frozenset[str]:
    return frozenset(_REF_LINE.findall(text))


def _budget(view: DesktopView) -> int:
    return max(0, view.limits.max_chars - _MARKER_CHARS)


def _skeleton(view: DesktopView, marker: str) -> Presentation | None:
    """The skeleton presentation of ``view``, or ``None`` when a skeleton of it
    would not help: too few regions, too small a cut, or a map that does not
    itself fit the budget (its left-out regions could never be expanded)."""
    bones: DesktopView = skeleton(view)
    if len(bones.nodes) < 2 or len(bones.nodes) * _SKELETON_CUT > len(view.nodes):
        return None
    body, omitted = fit_lines(render_lines(bones), _budget(view))
    if omitted:
        return None
    shown: frozenset[str] = _refs_in(body)
    return Presentation("skeleton", f"{marker}\n{body}", shown, shown)


def _diff(
    view: DesktopView,
    previous: DesktopView,
    previous_issued: frozenset[str],
    previous_expandable: frozenset[str],
) -> Presentation | None:
    """The diff presentation of ``view`` against ``previous``, or ``None`` when
    the delta rule prefers the whole view, either view was truncated (a diff
    would claim elements are gone that were only left out), or the changed
    lines do not fit (left-out changed refs would silently stop being
    actable, and the next diff would no longer show them)."""
    if previous.truncated or view.truncated:
        return None
    view_delta: ViewDelta = delta(previous, view)
    if not prefers_delta(view_delta, view):
        return None
    body, omitted = fit_lines(view_delta.changed, _budget(view))
    if omitted:
        return None
    changed_refs: frozenset[str] = frozenset(f"a{line.ref}" for line in view_delta.changed)
    present_refs: frozenset[str] = frozenset(f"a{node.ref}" for node in view.nodes)
    issued: frozenset[str] = (previous_issued & (present_refs - changed_refs)) | _refs_in(body)
    expandable: frozenset[str] = previous_expandable & present_refs
    if not view_delta.changed and not view_delta.removed:
        marker = f"# no change since your previous look ({view_delta.unchanged} lines unchanged)"
        return Presentation("diff", marker, issued, expandable)
    parts: list[str] = []
    if view_delta.changed:
        parts.append(f"{len(view_delta.changed)} new/changed lines")
    if view_delta.removed:
        parts.append(f"{view_delta.removed} gone")
    parts.append(f"{view_delta.unchanged} unchanged")
    marker = f"# changed since your previous look: {', '.join(parts)}"
    return Presentation("diff", f"{marker}\n{body}" if body else marker, issued, expandable)


def present(
    view: DesktopView,
    previous: DesktopView | None,
    previous_issued: frozenset[str],
    previous_expandable: frozenset[str],
) -> Presentation:
    """Present a fresh look. ``previous`` is the same run's previous look at
    the same window, or ``None`` for a first look (the caller checks the run
    and the window; a diff never crosses either)."""
    if previous is not None:
        shown: Presentation | None = _diff(view, previous, previous_issued, previous_expandable)
        if shown is not None:
            return shown
    if len(view.nodes) > DENSE_NODES:
        marker = (
            f"# dense window ({len(view.nodes)} elements): skeleton of its regions; "
            "call desktop_look with expand set to a region ref to read inside it"
        )
        shown = _skeleton(view, marker)
        if shown is not None:
            return shown
    body: str = render(view)
    return Presentation("full", body, _refs_in(body), frozenset())


def expand_presentation(
    view: DesktopView,
    ref: str,
    issued: frozenset[str],
    expandable: frozenset[str],
) -> Presentation | None:
    """Read inside one region of the skeleton ``view`` was presented as.

    The expansion renders from the already-read view, so it costs no new
    accessibility walk and every ref keeps the identity the skeleton showed.
    A region that is itself dense with sub-regions is presented as its own
    skeleton. ``None`` when ``ref`` was not an expandable region of this view.
    Previously issued and expandable refs stay so: the model can act on what
    it has read and expand another region of the same skeleton.
    """
    if ref not in expandable:
        return None
    nodes: tuple[ViewNode, ...] = view.nodes
    start: int | None = next((at for at, node in enumerate(nodes) if f"a{node.ref}" == ref), None)
    if start is None:
        return None
    root: ViewNode = nodes[start]
    inside: list[ViewNode] = [root]
    for node in nodes[start + 1 :]:
        if node.indent <= root.indent:
            break
        inside.append(node)
    subtree = DesktopView(
        nodes=tuple(replace(node, indent=node.indent - root.indent) for node in inside),
        truncated=view.truncated,
        limits=view.limits,
    )
    if len(subtree.nodes) > DENSE_NODES:
        marker = (
            f"# expanded region [{ref}], still dense ({len(subtree.nodes)} elements): "
            "skeleton of its regions; expand a region ref to read inside it"
        )
        shown: Presentation | None = _skeleton(subtree, marker)
        if shown is not None:
            return Presentation(
                "skeleton",
                shown.text,
                issued | shown.issued,
                expandable | shown.expandable,
            )
    body, _omitted = fit_lines(render_lines(subtree), _budget(view))
    marker = f"# expanded region [{ref}] from the skeleton"
    return Presentation("expanded", f"{marker}\n{body}", issued | _refs_in(body), expandable)
