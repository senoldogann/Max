"""Pure: the links of a whole page, with where each one sits (task 615).

``browser_links`` lists every link of the snapshot, past the viewport and
the view's budget, as ref, text and absolute web address. A link these
rules find hidden is left out and counted: one the snapshot marks
``aria-hidden`` (or inside such a subtree), one without a box or drawn at
most one pixel wide or high (the clipped "visually hidden" pattern), one
the page's script found no scroll reaches (``driver.link_reach``: wholly
before the page's start, past where the page scrolls with no scrolling
element around it, or fixed outside the viewport), or one inside a frame
that is itself left out. Without that read, only a link wholly before the
page's start (``left: -9999px``) counts as unreachable. Other ways a page hides a link (opacity,
clip-path, a transparent colour, a cover) are not detected, so a listed
link may still be invisible (review-523-r1). A link that exists on the
page but outside the viewport is kept and marked, so the model knows to
scroll before it sees it. Only http and https targets are listed;
``javascript:``, ``mailto:`` and the like are not web pages to open.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin, urlsplit

from maxd.browser.snapshot.nodes import Box, SnapshotLine, frame_owners, intersects, parents
from maxd.browser.snapshot.render import link_targets
from maxd.vault.redaction import clip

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
    """The page's viewport and scroll, and the boxes of the links the page's script
    found no scroll reaches (None: not read)."""

    width: float
    height: float
    scroll_x: float
    scroll_y: float
    unreachable: tuple[Box, ...] | None = None


def _same_box(one: Box, other: Box) -> bool:
    """Equal up to the rounding of the two reads."""
    return (
        abs(one.x - other.x) <= 1
        and abs(one.y - other.y) <= 1
        and abs(one.width - other.width) <= 1
        and abs(one.height - other.height) <= 1
    )


def _unreachable(box: Box, page: Viewport) -> bool:
    """One of the boxes the page's script found unreachable; without that read, wholly
    before the page's start."""
    if page.unreachable is not None:
        return any(_same_box(box, far) for far in page.unreachable)
    left, top = box.x + page.scroll_x, box.y + page.scroll_y
    return left + box.width <= 0 or top + box.height <= 0


def _own_placement(
    box: Box | None, width: float, height: float, scroll: Viewport | None
) -> Placement:
    """Where a box sits in a ``width`` by ``height`` viewport; ``scroll`` only for the page."""
    if box is None or box.width <= 1 or box.height <= 1:
        return "hidden"
    if scroll is not None and _unreachable(box, scroll):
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


def _label(line: SnapshotLine, redact: Callable[[str], str]) -> str:
    return clip(line.name, _MAX_LABEL_CHARS, redact) or "(no text)"


def _web_url(base_url: str, href: str, redact: Callable[[str], str]) -> str | None:
    """The absolute web address of ``href``, redacted whole before it is cut.

    A relative ``href`` takes the page's own address, which the snapshot's
    redaction never saw, so the joined address is redacted here before the
    cut (recheck of PR #565: a cut first showed most of an encoded value).
    """
    try:
        target = urljoin(base_url, href)
        scheme = urlsplit(target).scheme
    except ValueError:
        return None
    if scheme not in ("http", "https"):
        return None
    return clip(target, _MAX_URL_CHARS, redact)


def page_links(
    lines: Sequence[SnapshotLine],
    base_url: str,
    viewport: Viewport,
    limit: int,
    redact: Callable[[str], str],
) -> PageLinks:
    """At most ``limit`` web links of the whole page, in page order, and the hidden count.

    ``redact`` (the run's filled values) runs on each label and address
    before it is cut.
    """
    targets = link_targets(lines)
    placed = placements(lines, viewport)
    listed: list[PageLink] = []
    total = 0
    hidden = 0
    for index, line in enumerate(lines):
        href = targets.get(index)
        if line.role != "link" or line.ref is None or href is None:
            continue
        url = _web_url(base_url, href, redact)
        if url is None:
            continue
        if placed[index] == "hidden":
            hidden += 1
            continue
        total += 1
        if len(listed) < limit:
            listed.append(PageLink(line.ref, _label(line, redact), url, placed[index] == "in_view"))
    return PageLinks(tuple(listed), total, hidden)
