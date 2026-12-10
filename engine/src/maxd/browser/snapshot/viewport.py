"""Which lines are on screen: the viewport filter, overlays first, and refs at a pixel."""

import re
from collections.abc import Sequence

from maxd.browser.snapshot.nodes import (
    Box,
    SnapshotLine,
    frame_owners,
    intersects,
    parents,
)

# How far past the viewport, in CSS pixels, a line still counts as on screen.
VIEWPORT_MARGIN_PX: float = 300.0

_DIALOG_ROLES: frozenset[str] = frozenset({"dialog", "alertdialog"})
# Landmarks that are not dialogs by role but still sit in front of the page when their name says
# what they ask for. Only consent banners: words like "subscribe" or "privacy" also name sidebars,
# footers and inline forms of the page.
_OVERLAY_LANDMARKS: frozenset[str] = frozenset(
    {"region", "banner", "complementary", "contentinfo", "group", "form"}
)
_OVERLAY_NAME: re.Pattern[str] = re.compile(r"cookie|consent|gdpr|çerez", re.IGNORECASE)
_FRAME_OF_REF: re.Pattern[str] = re.compile(r"^(f\d+)?e")
# The roles a click on a part of them presses (a button's icon, a link's text): a pixel is judged
# by the nearest of them above the element under it.
_PRESSED_BY_PARTS: frozenset[str] = frozenset(
    {
        "button",
        "link",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "checkbox",
        "radio",
        "switch",
        "tab",
        "option",
        "combobox",
        "textbox",
        "searchbox",
        "slider",
    }
)


def viewport_filter(
    lines: Sequence[SnapshotLine], viewport_width: float, viewport_height: float, margin: float
) -> tuple[SnapshotLine, ...]:
    """Keep the lines whose box meets the viewport (plus ``margin``), their ancestors and their
    text/property lines."""
    parent_of: list[int | None] = parents(lines)
    owners: list[int | None] = frame_owners(lines, parent_of)
    visible: list[bool] = []
    for index, line in enumerate(lines):
        owner: int | None = owners[index]
        width: float = viewport_width
        height: float = viewport_height
        if owner is not None:
            owner_box: Box | None = lines[owner].box
            if owner_box is None or not visible[owner]:
                visible.append(False)
                continue
            width, height = owner_box.width, owner_box.height
        visible.append(line.box is not None and intersects(line.box, width, height, margin))
    keep: list[bool] = list(visible)
    # Children come after their parents, so one reverse pass suffices.
    for index in range(len(lines) - 1, -1, -1):
        parent: int | None = parent_of[index]
        if keep[index] and parent is not None:
            keep[parent] = True
    for index, line in enumerate(lines):
        owner_parent: int | None = parent_of[index]
        if line.box is None and owner_parent is not None and visible[owner_parent]:
            keep[index] = True
    return tuple(line for line, kept in zip(lines, keep, strict=True) if kept)


def _opens_overlay(line: SnapshotLine, viewport_width: float, viewport_height: float) -> bool:
    if line.box is None or not intersects(line.box, viewport_width, viewport_height, 0.0):
        return False
    if line.role in _DIALOG_ROLES:
        return True
    return line.role in _OVERLAY_LANDMARKS and _OVERLAY_NAME.search(line.name) is not None


def overlay_lines(
    lines: Sequence[SnapshotLine], viewport_width: float, viewport_height: float
) -> tuple[tuple[SnapshotLine, ...], int]:
    """The dialogs and the cookie consent banners that are open in the viewport, each with
    everything inside it, in page order, and how many there are. A dialog inside another one
    counts once, as part of the outer one. What stands in front of the page takes the clicks
    until it is answered or closed, so a view shows these lines first."""
    kept: list[SnapshotLine] = []
    count: int = 0
    inside_depth: int | None = None
    for line in lines:
        if inside_depth is not None and line.depth > inside_depth:
            kept.append(line)
            continue
        inside_depth = None
        if _opens_overlay(line, viewport_width, viewport_height):
            inside_depth = line.depth
            count += 1
            kept.append(line)
    return tuple(kept), count


def _page_origins(lines: Sequence[SnapshotLine]) -> list[tuple[float, float] | None]:
    """Where each line's frame starts in the page's viewport: (0, 0) for the top frame, an
    iframe's own place plus its frame's start for the lines inside it; ``None`` when an iframe
    holding the line has no box."""
    parent_of: list[int | None] = parents(lines)
    owners: list[int | None] = frame_owners(lines, parent_of)
    origins: list[tuple[float, float] | None] = []
    for index in range(len(lines)):
        owner: int | None = owners[index]
        if owner is None:
            origins.append((0.0, 0.0))
            continue
        outer: tuple[float, float] | None = origins[owner]
        owner_box: Box | None = lines[owner].box
        if outer is None or owner_box is None:
            origins.append(None)
        else:
            origins.append((outer[0] + owner_box.x, outer[1] + owner_box.y))
    return origins


def frame_origins(lines: Sequence[SnapshotLine]) -> tuple[tuple[float, float] | None, ...]:
    """Where each line's box is measured from, in the page's viewport: ``(0, 0)`` for the page
    itself, and where an iframe stands for a line inside it. ``None`` when an iframe holding the
    line has no box."""
    return tuple(_page_origins(lines))


def refs_at_point(lines: Sequence[SnapshotLine], x: float, y: float) -> tuple[str, ...]:
    """The refs of the elements a click at the viewport pixel (``x``, ``y``) may land on, as the
    snapshot drew the page: of the boxes holding the point, in an iframe too (its boxes count from
    where the frame stands), each that holds no other of them, put in the place of the nearest
    control above it (a button's icon presses the button), the smallest first. The snapshot does
    not say which of two boxes that overlap is on top, so both are named. Empty when no box holds
    the point (a canvas)."""
    parent_of: list[int | None] = parents(lines)
    holding: list[int] = []
    for index, (line, origin) in enumerate(zip(lines, _page_origins(lines), strict=True)):
        box: Box | None = line.box
        if line.ref is None or box is None or origin is None or box.width <= 0 or box.height <= 0:
            continue
        left: float = origin[0] + box.x
        top: float = origin[1] + box.y
        if left <= x < left + box.width and top <= y < top + box.height:
            holding.append(index)
    above: set[int] = set()
    for index in holding:
        parent: int | None = parent_of[index]
        while parent is not None:
            above.add(parent)
            parent = parent_of[parent]
    found: dict[str, float] = {}
    for index in holding:
        if index in above:
            continue
        chosen: int = index
        parent = index
        while parent is not None:
            if lines[parent].role in _PRESSED_BY_PARTS and lines[parent].ref is not None:
                chosen = parent
                break
            parent = parent_of[parent]
        chosen_box: Box | None = lines[chosen].box
        ref: str | None = lines[chosen].ref
        if ref is not None and chosen_box is not None and ref not in found:
            found[ref] = chosen_box.width * chosen_box.height
    return tuple(sorted(found, key=lambda ref: found[ref]))


def redrawn_ref(shown: Sequence[SnapshotLine], now: Sequence[SnapshotLine], ref: str) -> str | None:
    """The ref the control ``ref`` of the view ``shown`` has in the snapshot ``now``, once the page
    drew it anew: ``ref`` itself while ``now`` holds it, else the ref of the one line of ``now``
    of the same role and the same name, in the same frame. ``None`` when ``shown`` has no such
    line or it has no name, and when ``now`` has no alike line or several, which cannot be told
    apart."""
    before: SnapshotLine | None = next((line for line in shown if line.ref == ref), None)
    if before is None or not before.role or not before.name:
        return None
    if any(line.ref == ref for line in now):
        return ref
    frame: re.Match[str] | None = _FRAME_OF_REF.match(ref)
    alike: list[str] = [
        line.ref
        for line in now
        if line.ref is not None
        and line.role == before.role
        and line.name == before.name
        and (match := _FRAME_OF_REF.match(line.ref)) is not None
        and frame is not None
        and match.group(1) == frame.group(1)
    ]
    return alike[0] if len(alike) == 1 else None
