"""Where a page's links can be reached, for ``browser_links`` only (review-523-r1).

An adapter: one evaluate in the main document, inside the same guarded
read as the links' snapshot. It reports how far scrolling reaches (the
viewport cannot scroll along an axis whose overflow is hidden or clipped,
so there it reaches only what shows) and the boxes of links inside a
``position: fixed`` subtree that lie wholly outside the viewport: such a
link stays where it is whatever the scroll, so nobody ever sees it. A
result of the wrong shape adds nothing; the other hiding rules still apply.
"""

import dataclasses
from typing import cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from maxd.browser.driver.types import RawSnapshot

_REACH_SCRIPT = """() => {
  const root = document.documentElement;
  const overflow = (axis) => {
    const own = getComputedStyle(root)[axis];
    return own !== 'visible' || !document.body ? own : getComputedStyle(document.body)[axis];
  };
  const clipped = (axis) => ['hidden', 'clip'].includes(overflow(axis));
  const stuck = [];
  for (const link of document.querySelectorAll('a[href], area[href]')) {
    const r = link.getBoundingClientRect();
    if (r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight) continue;
    let top = link;
    while (top.offsetParent) top = top.offsetParent;
    if (getComputedStyle(top).position !== 'fixed') continue;
    stuck.push([r.x, r.y, r.width, r.height].map(Math.round));
  }
  const extent = document.scrollingElement || root;
  return {
    width: clipped('overflowX') ? scrollX + innerWidth : extent.scrollWidth,
    height: clipped('overflowY') ? scrollY + innerHeight : extent.scrollHeight,
    stuck,
  };
}"""

type _Box = tuple[int, int, int, int]


def _number(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value)


def _boxes(raw: object) -> tuple[_Box, ...] | None:
    if not isinstance(raw, list):
        return None
    boxes: list[_Box] = []
    for item in cast(list[object], raw):
        if not isinstance(item, list):
            return None
        numbers = [_number(value) for value in cast(list[object], item)]
        if len(numbers) != 4:
            return None
        x, y, width, height = numbers
        if x is None or y is None or width is None or height is None:
            return None
        boxes.append((x, y, width, height))
    return tuple(boxes)


def reach_from(raw: object, snapshot: RawSnapshot) -> RawSnapshot:
    """``snapshot`` with the evaluate's reach facts, or unchanged when their shape is wrong."""
    if not isinstance(raw, dict):
        return snapshot
    facts = cast(dict[str, object], raw)
    width, height = _number(facts.get("width")), _number(facts.get("height"))
    stuck = _boxes(facts.get("stuck"))
    if width is None or height is None or stuck is None:
        return snapshot
    return dataclasses.replace(snapshot, reach_width=width, reach_height=height, stuck_links=stuck)


async def with_link_reach(page: Page, snapshot: RawSnapshot) -> RawSnapshot:
    """``snapshot`` with where the page's links can be reached; unchanged when unreadable."""
    try:
        raw = cast(object, await page.evaluate(_REACH_SCRIPT))
    except PlaywrightError:
        return snapshot
    return reach_from(raw, snapshot)
