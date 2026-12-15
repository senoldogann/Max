"""How one look is presented: full view, skeleton, diff, or an expanded region.

Pure functions over built views, so the service only keeps the previous look
and the refs it issued. A window is dense when its fitted full view would omit
lines; a dense window is presented as its skeleton (the regions and what they
hold, plus every focused, interactive or text node no region covers, so a
top-level control is never hidden) and a region is read by expanding its ref.
A repeat look at the same window is presented as a diff when the existing
:func:`~maxd.desktop.view.diff.prefers_delta` rule says the diff is clearly
smaller. Refs a presentation shows become actable; a diff also keeps the
refs issued before whose elements remain outside every raw container or in the
same verified, unchanged container. Refs a dirty scope withholds are not reissued
until a look or expansion prints them again.

Every presentation fits ``view.limits.max_chars`` whole, marker included. The
marker is Max's own instruction line, kept apart in
:attr:`Presentation.marker` so the service can put it outside the untrusted
fence; ``text`` is the marker and the screen-derived body together. Screen
text that would close that fence is escaped before fitting, so the escape
cannot push a fitted presentation past the budget.
"""

import re
from dataclasses import dataclass, replace
from typing import Literal

from maxd.desktop.view.diff import ViewDelta, delta, prefers_delta
from maxd.desktop.view.nodes import INTERACTIVE_ROLES, DesktopView, ViewNode
from maxd.desktop.view.render import Line, fit_lines, render_lines, role_name, search
from maxd.desktop.view.scopes import can_carry, changed_scopes
from maxd.desktop.view.skeleton import skeleton

#: A skeleton must cut the line count by at least this much to be worth the
#: extra expand round trip; a flat window of groups each holding one control
#: is read better as the fitted full view, which prioritises the controls.
_SKELETON_CUT: int = 4
_TEXT_ROLE: str = "AXStaticText"
_REGION_LABEL_CHARS: int = 40

_REF_LINE: re.Pattern[str] = re.compile(r"^\s*\[(a[0-9]+)\]", re.MULTILINE)
_FENCE_CLOSE: re.Pattern[str] = re.compile(r"</(?=untrusted-desktop)", re.IGNORECASE)

Kind = Literal["full", "skeleton", "diff", "expanded", "search"]

#: The most matching lines one search shows; the marker names the total
#: when more matched, so the model narrows the query instead of paging.
SEARCH_HIT_LIMIT: int = 20


@dataclass(frozen=True, slots=True)
class Presentation:
    """What one look shows, and which refs it makes actable and expandable.

    ``marker`` is Max's own instruction line (empty for a full view), also
    the first line of ``text``; the rest of ``text`` is screen-derived.
    ``skeleton_presented`` says the model is working from a skeleton of this
    window (this look, an expansion of it, or a diff since), so a diff must
    keep saying where its lines sit until a full view is shown.
    """

    kind: Kind
    text: str
    marker: str
    issued: frozenset[str]
    expandable: frozenset[str]
    withdrawn: frozenset[str]
    has_changes: bool
    skeleton_presented: bool = False


def _refs_in(text: str) -> frozenset[str]:
    return frozenset(_REF_LINE.findall(text))


def _body_budget(view: DesktopView, marker: str) -> int:
    """Room for the screen-derived body inside the character budget, once
    the marker line and its newline are counted."""
    return max(0, view.limits.max_chars - len(marker) - 1)


def _escaped(lines: tuple[Line, ...]) -> tuple[Line, ...]:
    """Lines with any fence-closing tag in screen text escaped, before fitting."""
    return tuple(replace(line, text=_FENCE_CLOSE.sub(r"<\\/", line.text)) for line in lines)


def _subtree_end(view: DesktopView, start: int) -> int:
    end: int = start + 1
    while end < len(view.nodes) and view.nodes[end].indent > view.nodes[start].indent:
        end += 1
    return end


def _root_ref(view: DesktopView, bones: DesktopView) -> int | None:
    """The skeleton bone that is the view's root, or ``None``: only a first
    bone whose subtree spans the whole view is the root. An untitled window
    emits no line, so its first region (a toolbar, say) is a real region,
    expandable like the rest, not a root that can never be read inside."""
    if not bones.nodes:
        return None
    first: ViewNode = bones.nodes[0]
    start: int = next(at for at, node in enumerate(view.nodes) if node.ref == first.ref)
    if start == 0 and _subtree_end(view, start) == len(view.nodes):
        return first.ref
    return None


def _expandable_regions(view: DesktopView, regions_shown: frozenset[str]) -> frozenset[str]:
    """The non-root skeleton regions of the fresh ``view`` that were already
    shown to the model: what a diff may make expandable again, recomputed
    from the current view rather than carried from before an act."""
    bones: DesktopView = skeleton(view)
    root_ref: int | None = _root_ref(view, bones)
    return frozenset(f"a{bone.ref}" for bone in bones.nodes if bone.ref != root_ref) & regions_shown


def _skeleton(view: DesktopView, marker: str) -> Presentation | None:
    """The skeleton presentation of ``view``, or ``None`` when a skeleton of it
    would not help: too few regions, too small a cut, or a map (regions plus
    the uncovered focused, interactive and text nodes) that does not itself
    fit the budget, whose left-out regions could never be expanded and whose
    left-out controls would be hidden. The root region is shown but never
    expandable: expanding it could only return the same skeleton."""
    bones: DesktopView = skeleton(view)
    if len(bones.nodes) < 2 or len(bones.nodes) * _SKELETON_CUT > len(view.nodes):
        return None
    at_by_ref: dict[int, int] = {node.ref: at for at, node in enumerate(view.nodes)}
    root_ref: int | None = _root_ref(view, bones)
    regions: tuple[ViewNode, ...] = tuple(bone for bone in bones.nodes if bone.ref != root_ref)
    covered: set[int] = set()
    for bone in regions:
        start: int = at_by_ref[bone.ref]
        covered.update(range(start, _subtree_end(view, start)))
    bone_refs: set[int] = {bone.ref for bone in bones.nodes}
    shown: list[tuple[int, ViewNode]] = [(at_by_ref[bone.ref], bone) for bone in bones.nodes]
    # The focused node is always shown, even inside a region: it is where
    # typing would go, and the skeleton must not hide it. Other uncovered
    # interactive and text nodes are shown so no top-level control is hidden.
    shown.extend(
        (at, node)
        for at, node in enumerate(view.nodes)
        if node.ref not in bone_refs
        and (
            node.focused
            or (at not in covered and (node.role in INTERACTIVE_ROLES or node.role == _TEXT_ROLE))
        )
    )
    shown.sort(key=lambda pair: pair[0])
    lines_view = DesktopView(
        nodes=tuple(node for _at, node in shown),
        truncated=view.truncated,
        limits=view.limits,
        scopes=view.scopes,
    )
    body, omitted = fit_lines(_escaped(render_lines(lines_view)), _body_budget(view, marker))
    if omitted:
        return None
    issued: frozenset[str] = _refs_in(body)
    expandable: frozenset[str] = frozenset(f"a{bone.ref}" for bone in regions) & issued
    return Presentation(
        "skeleton", f"{marker}\n{body}", marker, issued, expandable, frozenset(), False, True
    )


def _region_of(view: DesktopView, regions: dict[int, ViewNode], line: Line) -> str:
    """The skeleton region a changed line sits in, said on the line itself:
    after a skeleton the model has only seen the map, so a bare changed line
    does not say where in the window it is."""
    at: int | None = next((i for i, node in enumerate(view.nodes) if node.ref == line.ref), None)
    if at is None:
        return ""
    stack: list[ViewNode] = []
    for node in view.nodes[: at + 1]:
        del stack[node.indent :]
        stack.append(node)
    region: ViewNode | None = next((node for node in reversed(stack) if node.ref in regions), None)
    if region is None:
        return ""
    label: str = region.label[:_REGION_LABEL_CHARS]
    named: str = f' "{label}"' if label else ""
    return f" (in [a{region.ref}] {role_name(region)}{named})"


def _issued_after_diff(
    view: DesktopView, previous: DesktopView, previously_issued: frozenset[str], body: str
) -> tuple[frozenset[str], frozenset[str]]:
    printed = _refs_in(body)
    dirty = changed_scopes(previous.scopes, view.scopes)
    issued = set(printed)
    withdrawn: set[str] = set()
    for node in view.nodes:
        ref = f"a{node.ref}"
        if ref not in previously_issued or ref in printed:
            continue
        if can_carry(node.ref, previous.scopes, view.scopes, dirty):
            issued.add(ref)
        else:
            withdrawn.add(ref)
    return frozenset(issued), frozenset(withdrawn)


def _with_withdrawn_count(view: DesktopView, marker: str, body: str, count: int) -> str:
    if not count:
        return marker
    suffix = f"; {count} refs withdrawn"
    remaining = view.limits.max_chars - len(marker) - (len(body) + 1 if body else 0)
    if len(suffix) > remaining:
        return marker
    selection = "; selection is not shown"
    before, _, after = marker.partition(selection)
    return before + suffix + selection + after


def _unchanged(view_delta: ViewDelta, skeleton_presented: bool) -> str:
    if skeleton_presented:
        return f"{view_delta.unchanged} unchanged elsewhere in the window"
    return f"{view_delta.unchanged} unchanged"


def _changed_lines(
    view: DesktopView, view_delta: ViewDelta, skeleton_presented: bool
) -> tuple[Line, ...]:
    """The changed lines, each saying which skeleton region it sits in
    when the model is still working from a skeleton."""
    changed: tuple[Line, ...] = view_delta.changed
    if not skeleton_presented:
        return changed
    bones: DesktopView = skeleton(view)
    root_ref: int | None = _root_ref(view, bones)
    regions: dict[int, ViewNode] = {node.ref: node for node in bones.nodes if node.ref != root_ref}
    return tuple(
        replace(line, text=line.text + _region_of(view, regions, line)) for line in changed
    )


def _diff(
    view: DesktopView,
    previous: DesktopView,
    skeleton_presented: bool,
    previous_issued: frozenset[str],
    regions_shown: frozenset[str],
) -> Presentation | None:
    """The diff presentation of ``view`` against ``previous``, or ``None`` when
    the delta rule prefers the whole view, either view was truncated (a diff
    would claim elements are gone that were only left out), or the changed
    lines do not fit (left-out changed refs would silently stop being
    actable, and the next diff would no longer show them). A previously
    issued ref is carried only when its line was not printed: a printed line
    means its context changed, and the ref is actable again only as shown
    here, beside the data it now acts on. Expandable regions are recomputed
    from the fresh view (its non-root skeleton regions that were already
    shown), so a region stops being expandable after an act but becomes so
    again on the next look's diff."""
    if previous.truncated or view.truncated:
        return None
    view_delta: ViewDelta = delta(previous, view)
    if not prefers_delta(view_delta, view):
        return None
    has_changes = bool(view_delta.changed or view_delta.removed or view.scopes != previous.scopes)
    marker = _diff_marker(view_delta, skeleton_presented, has_changes)
    changed: tuple[Line, ...] = _changed_lines(view, view_delta, skeleton_presented)
    body, omitted = fit_lines(_escaped(changed), _body_budget(view, marker))
    if omitted or len(marker) > view.limits.max_chars:
        return None
    issued, withdrawn = _issued_after_diff(view, previous, previous_issued, body)
    marker = _with_withdrawn_count(view, marker, body, len(withdrawn))
    expandable = _expandable_regions(view, regions_shown)
    text: str = f"{marker}\n{body}" if body else marker
    return Presentation(
        "diff", text, marker, issued, expandable, withdrawn, has_changes, skeleton_presented
    )


def _diff_marker(delta: ViewDelta, skeleton_presented: bool, has_changes: bool) -> str:
    unchanged = _unchanged(delta, skeleton_presented)
    if not has_changes:
        return "# no change in the elements shown since your previous look; " + (
            f"selection is not shown ({unchanged})"
        )
    parts: list[str] = []
    if delta.changed:
        parts.append(f"{len(delta.changed)} new/changed lines")
    if delta.removed:
        parts.append(f"{delta.removed} gone")
    parts.append(unchanged)
    # Selection is not represented; a window-level toolbar can still act on it.
    return f"# changed since your previous look: {', '.join(parts)}; selection is not shown"


def present(
    view: DesktopView,
    previous: DesktopView | None,
    skeleton_presented: bool,
    previous_issued: frozenset[str],
    regions_shown: frozenset[str],
) -> Presentation:
    """Present a fresh look. ``previous`` is the same run's previous look at
    the same window, or ``None`` for a first look (the caller checks the run
    and the window; a diff never crosses either). ``skeleton_presented`` says
    the model is still working from a skeleton of this window (no full view
    since), so a diff keeps saying where its changed lines sit, and
    ``regions_shown`` the region refs it has been shown, so the diff can
    make the ones still present expandable again. Dense means the fitted
    full view would omit lines: a window of many short controls that fits
    whole is read whole."""
    if previous is not None:
        shown: Presentation | None = _diff(
            view, previous, skeleton_presented, previous_issued, regions_shown
        )
        if shown is not None:
            return shown
    body, omitted = fit_lines(_escaped(render_lines(view)), view.limits.max_chars)
    if omitted:
        marker = (
            f"# dense window ({len(view.nodes)} elements): skeleton of its regions; "
            "call desktop_look with expand set to a region ref to read inside it"
        )
        shown = _skeleton(view, marker)
        if shown is not None:
            return shown
    return Presentation("full", body, "", _refs_in(body), frozenset(), frozenset(), False)


def expand_presentation(
    view: DesktopView,
    ref: str,
    issued: frozenset[str],
    expandable: frozenset[str],
) -> Presentation | None:
    """Read inside one region of the skeleton ``view`` was presented as.

    The expansion renders from the already-read view, so it costs no new
    accessibility walk and every ref keeps the identity the skeleton showed.
    A region whose fitted view would omit lines is presented as its own
    skeleton when it has sub-regions. ``None`` when ``ref`` was not an
    expandable region of this view. Previously issued and expandable refs
    stay so: the model can act on what it has read and expand another region
    of the same skeleton.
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
        scopes=view.scopes,
    )
    marker = f"# expanded region [{ref}] from the skeleton"
    body, omitted = fit_lines(_escaped(render_lines(subtree)), _body_budget(view, marker))
    if omitted:
        dense_marker = (
            f"# expanded region [{ref}], still dense ({len(subtree.nodes)} elements): "
            "skeleton of its regions; expand a region ref to read inside it"
        )
        shown: Presentation | None = _skeleton(subtree, dense_marker)
        if shown is not None:
            return replace(
                shown, issued=issued | shown.issued, expandable=expandable | shown.expandable
            )
    return Presentation(
        "expanded",
        f"{marker}\n{body}",
        marker,
        issued | _refs_in(body),
        expandable,
        frozenset(),
        False,
        True,
    )


def search_presentation(view: DesktopView, query: str) -> Presentation:
    """The elements of the full ``view`` matching ``query``, as one search
    result (task 354): at most :data:`SEARCH_HIT_LIMIT` lines, each with
    its ref and nearest named ancestor, and a marker naming how many of
    the total are shown. The search runs on the captured view, never the
    skeleton-pruned one, so an element a skeleton left out is found; the
    refs shown are the ones made actable. The marker is Max's own line,
    kept apart for the fence like a look's; hit lines are escaped before
    the budget is checked, and hits drop from the end until marker and
    body fit ``view.limits.max_chars`` whole."""
    hits, total = search(view, query, SEARCH_HIT_LIMIT)
    shown: list[str] = [_FENCE_CLOSE.sub(r"<\\/", hit) for hit in hits]
    while True:
        marker = (
            f"# search: showing {len(shown)} of {total}"
            if total > len(shown)
            else f"# search: {total} {'match' if total == 1 else 'matches'}"
        )
        body = "\n".join(shown)
        if len(marker) + 1 + len(body) <= view.limits.max_chars or not shown:
            break
        shown.pop()
    text = f"{marker}\n{body}" if body else marker
    return Presentation("search", text, marker, _refs_in(body), frozenset(), frozenset(), False)
