"""Ref marks on the screenshot the model gets (task 559, ported from Dot's
``browser/labels.py`` at ``c72dfdb3e``, see ``docs/browser-parity.md``).

The picture carries a small badge holding an element's ref from the latest
aria snapshot at the top-left of each interactive element that meets the
viewport, at most :data:`MARK_CAP` of them, in snapshot order. Placement is
a pure function of the snapshot lines; the driver draws the badges as a
page overlay for the shot and removes it after, so no image library is
needed and the page is left as it was.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from maxd.browser.snapshot import SnapshotLine, frame_origins

#: How many refs one picture carries. Past this the first ones in the
#: snapshot are marked and the rest are left to the snapshot's text: a page
#: of hundreds of controls would otherwise be a field of badges (Dot).
MARK_CAP = 40

#: What the model acts on by a ref. A heading or a layout box is not one of
#: these, and a mark on it would spend the cap on something not pressed.
INTERACTIVE_ROLES = frozenset(
    {
        "button",
        "checkbox",
        "combobox",
        "link",
        "menuitem",
        "menuitemcheckbox",
        "menuitemradio",
        "option",
        "radio",
        "searchbox",
        "slider",
        "spinbutton",
        "switch",
        "tab",
        "textbox",
        "treeitem",
    }
)


@dataclass(frozen=True, slots=True)
class RefMark:
    """One badge: the ref, and where its top-left stands in viewport CSS pixels."""

    ref: str
    x: float
    y: float


def mark_placements(
    lines: Sequence[SnapshotLine], viewport_width: int, viewport_height: int
) -> tuple[RefMark, ...]:
    """The refs to mark, in snapshot order: interactive, in the viewport, capped.

    A line inside an iframe is placed from where the iframe stands; a line
    whose frame has no box, a duplicate ref, and a box with no size are
    skipped. The badge is kept inside the viewport so a mark at an edge
    stays readable.
    """
    if viewport_width <= 0 or viewport_height <= 0:
        return ()
    found: list[RefMark] = []
    seen: set[str] = set()
    for line, origin in zip(lines, frame_origins(lines), strict=True):
        if len(found) >= MARK_CAP:
            break
        box, ref = line.box, line.ref
        if (
            ref is None
            or ref in seen
            or line.role not in INTERACTIVE_ROLES
            or origin is None
            or box is None
            or box.width <= 0
            or box.height <= 0
        ):
            continue
        left, top = origin[0] + box.x, origin[1] + box.y
        if not (
            left < viewport_width
            and left + box.width > 0
            and top < viewport_height
            and top + box.height > 0
        ):
            continue
        seen.add(ref)
        found.append(
            RefMark(
                ref=ref,
                x=min(max(left, 0.0), float(viewport_width)),
                y=min(max(top, 0.0), float(viewport_height)),
            )
        )
    return tuple(found)


def overlay_script(marks: Sequence[RefMark]) -> str:
    """The script that draws ``marks`` as badges over the page, for one shot.

    The badges sit in one fixed overlay the driver removes right after the
    screenshot. Ref text is set with ``textContent``, never parsed as HTML,
    so a ref cannot break out of its badge.
    """
    placed = json.dumps(
        [{"ref": mark.ref, "x": mark.x, "y": mark.y} for mark in marks],
        separators=(",", ":"),
    )
    return (
        "() => {"
        "const root = document.createElement('div');"
        "root.id = 'max-ref-marks';"
        "root.style.cssText = 'position:fixed;inset:0;z-index:2147483647;"
        "pointer-events:none;margin:0;padding:0';"
        f"for (const mark of {placed}) {{"
        "const badge = document.createElement('span');"
        "badge.textContent = mark.ref;"
        "badge.style.cssText = 'position:absolute;background:#ff6000;color:#fff;"
        "font:600 12px/1.4 system-ui,sans-serif;padding:0 4px;border-radius:2px;"
        "pointer-events:none';"
        "badge.style.left = mark.x + 'px';"
        "badge.style.top = mark.y + 'px';"
        "root.appendChild(badge);"
        "}"
        "document.documentElement.appendChild(root);"
        "}"
    )


#: The script that takes the badge overlay back out of the page.
REMOVE_OVERLAY_SCRIPT = "() => document.getElementById('max-ref-marks')?.remove()"
