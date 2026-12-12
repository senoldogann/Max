"""How one look is presented: full view, skeleton, diff, or an expanded region.

Pure functions over built views, so the service only keeps the previous look
and the refs it issued. A window is dense when its fitted full view would omit
lines; a dense window is presented as its skeleton (the regions and what they
hold, plus every focused, interactive or text node no region covers, so a
top-level control is never hidden) and a region is read by expanding its ref.
A repeat look at the same window is presented as a diff when the existing
:func:`~maxd.desktop.view.diff.prefers_delta` rule says the diff is clearly
smaller. Refs a presentation shows become actable; a diff also keeps the
previously issued refs whose enclosing row, cell or group is unchanged, so
the model can still act on what it saw before without looking again.

Every presentation fits ``view.limits.max_chars`` whole, marker included. The
marker is Max's own instruction line, kept apart in
:attr:`Presentation.marker` so the service can put it outside the untrusted
fence; ``text`` is the marker and the screen-derived body together.
"""

import re
from dataclasses import dataclass, replace
from typing import Literal

from maxd.desktop.view.diff import ViewDelta, delta, prefers_delta
from maxd.desktop.view.nodes import INTERACTIVE_ROLES, DesktopView, ViewNode
from maxd.desktop.view.render import Line, fit_lines, render_lines, role_name
from maxd.desktop.view.skeleton import skeleton

#: A skeleton must cut the line count by at least this much to be worth the
#: extra expand round trip; a flat window of groups each holding one control
#: is read better as the fitted full view, which prioritises the controls.
_SKELETON_CUT: int = 4
_TEXT_ROLE: str = "AXStaticText"
_REGION_LABEL_CHARS: int = 40

_REF_LINE: re.Pattern[str] = re.compile(r"^\s*\[(a[0-9]+)\]", re.MULTILINE)

Kind = Literal["full", "skeleton", "diff", "expanded"]


@dataclass(frozen=True, slots=True)
class Presentation:
    """What one look shows, and which refs it makes actable and expandable.

    ``marker`` is Max's own instruction line (empty for a full view), also
    the first line of ``text``; the rest of ``text`` is screen-derived.
    """

    kind: Kind
    text: str
    marker: str
    issued: frozenset[str]
    expandable: frozenset[str]


def _refs_in(text: str) -> frozenset[str]:
    return frozenset(_REF_LINE.findall(text))


def _body_budget(view: DesktopView, marker: str) -> int:
    """Room for the screen-derived body inside the character budget, once
    the marker line and its newline are counted."""
    return max(0, view.limits.max_chars - len(marker) - 1)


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
    root_ref: int = bones.nodes[0].ref
    covered: set[int] = set()
    for bone in bones.nodes[1:]:
        start: int = at_by_ref[bone.ref]
        end: int = start + 1
        while end < len(view.nodes) and view.nodes[end].indent > bone.indent:
            end += 1
        covered.update(range(start, end))
    bone_refs: set[int] = {bone.ref for bone in bones.nodes}
    shown: list[tuple[int, ViewNode]] = [(at_by_ref[bone.ref], bone) for bone in bones.nodes]
    shown.extend(
        (at, node)
        for at, node in enumerate(view.nodes)
        if at not in covered
        and node.ref not in bone_refs
        and (node.focused or node.role in INTERACTIVE_ROLES or node.role == _TEXT_ROLE)
    )
    shown.sort(key=lambda pair: pair[0])
    lines_view = DesktopView(
        nodes=tuple(node for _at, node in shown),
        truncated=view.truncated,
        limits=view.limits,
    )
    body, omitted = fit_lines(render_lines(lines_view), _body_budget(view, marker))
    if omitted:
        return None
    issued: frozenset[str] = _refs_in(body)
    expandable: frozenset[str] = (
        frozenset(f"a{bone.ref}" for bone in bones.nodes if bone.ref != root_ref) & issued
    )
    return Presentation("skeleton", f"{marker}\n{body}", marker, issued, expandable)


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
    region: ViewNode | None = next(
        (node for node in reversed(stack[1:]) if node.ref in regions), None
    )
    if region is None:
        return ""
    label: str = region.label[:_REGION_LABEL_CHARS]
    named: str = f' "{label}"' if label else ""
    return f" (in [a{region.ref}] {role_name(region)}{named})"


def _diff(
    view: DesktopView,
    previous: DesktopView,
    previous_kind: Kind | None,
    previous_issued: frozenset[str],
    previous_expandable: frozenset[str],
) -> Presentation | None:
    """The diff presentation of ``view`` against ``previous``, or ``None`` when
    the delta rule prefers the whole view, either view was truncated (a diff
    would claim elements are gone that were only left out), or the changed
    lines do not fit (left-out changed refs would silently stop being
    actable, and the next diff would no longer show them). A previously
    issued ref is carried only when its line was not printed: a printed line
    means its enclosing row, cell or group changed, and the ref is actable
    again only as shown here, beside the data it now acts on."""
    if previous.truncated or view.truncated:
        return None
    view_delta: ViewDelta = delta(previous, view)
    if not prefers_delta(view_delta, view):
        return None
    after_skeleton: bool = previous_kind == "skeleton"
    unchanged: str = (
        f"{view_delta.unchanged} unchanged elsewhere in the window"
        if after_skeleton
        else f"{view_delta.unchanged} unchanged"
    )
    if not view_delta.changed and not view_delta.removed:
        marker = (
            "# no change in the elements shown since your previous look; "
            f"selection is not shown ({unchanged})"
        )
        issued = previous_issued & {f"a{node.ref}" for node in view.nodes}
        expandable = previous_expandable & {f"a{node.ref}" for node in view.nodes}
        return Presentation("diff", marker, marker, issued, expandable)
    parts: list[str] = []
    if view_delta.changed:
        parts.append(f"{len(view_delta.changed)} new/changed lines")
    if view_delta.removed:
        parts.append(f"{view_delta.removed} gone")
    parts.append(unchanged)
    marker = f"# changed since your previous look: {', '.join(parts)}"
    changed: tuple[Line, ...] = view_delta.changed
    if after_skeleton:
        regions: dict[int, ViewNode] = {node.ref: node for node in skeleton(view).nodes}
        changed = tuple(
            replace(line, text=line.text + _region_of(view, regions, line)) for line in changed
        )
    body, omitted = fit_lines(changed, _body_budget(view, marker))
    if omitted:
        return None
    changed_refs: frozenset[str] = frozenset(f"a{line.ref}" for line in changed)
    present_refs: frozenset[str] = frozenset(f"a{node.ref}" for node in view.nodes)
    issued = (previous_issued & (present_refs - changed_refs)) | _refs_in(body)
    expandable = previous_expandable & present_refs
    text: str = f"{marker}\n{body}" if body else marker
    return Presentation("diff", text, marker, issued, expandable)


def present(
    view: DesktopView,
    previous: DesktopView | None,
    previous_kind: Kind | None,
    previous_issued: frozenset[str],
    previous_expandable: frozenset[str],
) -> Presentation:
    """Present a fresh look. ``previous`` is the same run's previous look at
    the same window, or ``None`` for a first look (the caller checks the run
    and the window; a diff never crosses either). ``previous_kind`` is how
    that look was presented, so a diff after a skeleton can say where its
    changed lines sit. Dense means the fitted full view would omit lines:
    a window of many short controls that fits whole is read whole."""
    if previous is not None:
        shown: Presentation | None = _diff(
            view, previous, previous_kind, previous_issued, previous_expandable
        )
        if shown is not None:
            return shown
    body, omitted = fit_lines(render_lines(view), view.limits.max_chars)
    if omitted:
        marker = (
            f"# dense window ({len(view.nodes)} elements): skeleton of its regions; "
            "call desktop_look with expand set to a region ref to read inside it"
        )
        shown = _skeleton(view, marker)
        if shown is not None:
            return shown
    return Presentation("full", body, "", _refs_in(body), frozenset())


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
    )
    marker = f"# expanded region [{ref}] from the skeleton"
    body, omitted = fit_lines(render_lines(subtree), _body_budget(view, marker))
    if omitted:
        dense_marker = (
            f"# expanded region [{ref}], still dense ({len(subtree.nodes)} elements): "
            "skeleton of its regions; expand a region ref to read inside it"
        )
        shown: Presentation | None = _skeleton(subtree, dense_marker)
        if shown is not None:
            return Presentation(
                "skeleton",
                shown.text,
                shown.marker,
                issued | shown.issued,
                expandable | shown.expandable,
            )
    return Presentation(
        "expanded", f"{marker}\n{body}", marker, issued | _refs_in(body), expandable
    )
