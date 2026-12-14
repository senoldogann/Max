"""Pure: the links of a whole page, with where each one sits (task 615).

``browser_links`` lists every link of the snapshot, past the viewport and
the view's budget, as ref, text and absolute web address. A link nobody can
see is left out and counted: one the snapshot marks ``aria-hidden`` (or
inside such a subtree), one without a box or drawn at most one pixel wide
or high (the clipped "visually hidden" pattern), one placed wholly before
the page's start (``left: -9999px``), or one inside a frame that is itself
left out. A link that exists on the page but outside the viewport is kept
and marked, so the model knows to scroll before it sees it. Only http and
https targets are listed; ``javascript:``, ``mailto:`` and the like are not
web pages to open.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin, urlsplit

from maxd.browser.snapshot.nodes import Box, SnapshotLine, frame_owners, intersects, parents
from maxd.browser.snapshot.render import link_targets

type Placement = Literal["in_view", "off_view", "hidden"]

_MAX_URL_CHARS = 300
_MAX_LABEL_CHARS = 120
_HIDDEN_ATTR = "aria-hidden"


@dataclass(frozen=True, slots=True)
class PageLink:
    """One listed link: its ref, its text, its absolute address and whether it is in view."""

    ref: str
    label: str
    url: str
    in_view: bool


@dataclass(frozen=True, slots=True)
class PageLinks:
    """The listed links in page order, how many visible links there are in all, and
    how many were left out as hidden."""

    links: tuple[PageLink, ...]
    total: int
    hidden: int


@dataclass(frozen=True, slots=True)
class Viewport:
    width: float
    height: float
    scroll_x: float
    scroll_y: float


def _own_placement(
    box: Box | None, width: float, height: float, scroll: Viewport | None
) -> Placement:
    """Where a box sits in a ``width`` by ``height`` viewport; ``scroll`` only for the page."""
    if box is None or box.width <= 1 or box.height <= 1:
        return "hidden"
    if scroll is not None and (
        box.x + box.width + scroll.scroll_x <= 0 or box.y + box.height + scroll.scroll_y <= 0
    ):
        return "hidden"
    return "in_view" if intersects(box, width, height, 0.0) else "off_view"


def placements(lines: Sequence[SnapshotLine], viewport: Viewport) -> tuple[Placement, ...]:
    """Each line's placement; a frame's lines are judged in the frame, then by the frame."""
    parent_of = parents(lines)
    owners = frame_owners(lines, parent_of)
    found: list[Placement] = []
    for index, line in enumerate(lines):
        if _aria_hidden(lines, parent_of, index):
            found.append("hidden")
            continue
        owner = owners[index]
        if owner is None:
            found.append(_own_placement(line.box, viewport.width, viewport.height, viewport))
            continue
        frame = lines[owner].box
        outer = found[owner]
        inner = (
            _own_placement(line.box, frame.width, frame.height, None)
            if frame is not None
            else "hidden"
        )
        found.append("hidden" if "hidden" in (outer, inner) else min(outer, inner, key=_rank))
    return tuple(found)


def _rank(placement: Placement) -> int:
    return {"off_view": 0, "in_view": 1, "hidden": 2}[placement]


def _aria_hidden(
    lines: Sequence[SnapshotLine], parent_of: Sequence[int | None], index: int
) -> bool:
    current: int | None = index
    while current is not None:
        if _HIDDEN_ATTR in lines[current].attrs:
            return True
        current = parent_of[current]
    return False


def _label(line: SnapshotLine) -> str:
    label = " ".join(line.name.split()) or "(no text)"
    return label if len(label) <= _MAX_LABEL_CHARS else f"{label[: _MAX_LABEL_CHARS - 1]}…"


def _web_url(base_url: str, href: str) -> str | None:
    try:
        target = urljoin(base_url, href)
        scheme = urlsplit(target).scheme
    except ValueError:
        return None
    if scheme not in ("http", "https"):
        return None
    return target if len(target) <= _MAX_URL_CHARS else f"{target[: _MAX_URL_CHARS - 1]}…"


def page_links(
    lines: Sequence[SnapshotLine], base_url: str, viewport: Viewport, limit: int
) -> PageLinks:
    """At most ``limit`` web links of the whole page, in page order, and the hidden count."""
    targets = link_targets(lines)
    placed = placements(lines, viewport)
    listed: list[PageLink] = []
    total = 0
    hidden = 0
    for index, line in enumerate(lines):
        href = targets.get(index)
        if line.role != "link" or line.ref is None or href is None:
            continue
        url = _web_url(base_url, href)
        if url is None:
            continue
        if placed[index] == "hidden":
            hidden += 1
            continue
        total += 1
        if len(listed) < limit:
            listed.append(PageLink(line.ref, _label(line), url, placed[index] == "in_view"))
    return PageLinks(tuple(listed), total, hidden)
