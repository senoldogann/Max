"""Where a page's links can be reached, for ``browser_links`` only (review-523-r1).

An adapter: one evaluate in the main document, inside the same guarded
read as the links' snapshot. It returns the boxes of the links (and frames)
outside the viewport that no scroll reveals, judged one by one (review 523
r2): one wholly before the page's start, or past where the page itself
scrolls (along an axis whose overflow is hidden or clipped it reaches only
what shows), unless an element around it scrolls, as the main column of an
app does inside a clipped page; and one inside a ``position: fixed``
subtree, which stays where it is whatever the page's scroll, unless an
element inside that subtree scrolls. A result of the wrong shape adds
nothing; the other hiding rules still apply.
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
  const extent = document.scrollingElement || root;
  const reachX = clipped('overflowX') ? scrollX + innerWidth : extent.scrollWidth;
  const reachY = clipped('overflowY') ? scrollY + innerHeight : extent.scrollHeight;
  const scrolls = new Map();
  const scroller = (el) => {
    if (!scrolls.has(el)) {
      const style = getComputedStyle(el);
      const can = (value) => value === 'auto' || value === 'scroll';
      scrolls.set(el, (can(style.overflowY) && el.scrollHeight > el.clientHeight)
        || (can(style.overflowX) && el.scrollWidth > el.clientWidth));
    }
    return scrolls.get(el);
  };
  const up = (el) => el.parentElement
    || (el.parentNode instanceof ShadowRoot ? el.parentNode.host : null);
  const scrolledUpTo = (link, last) => {
    for (let el = up(link); el && el !== root && el !== document.body; el = up(el)) {
      if (scroller(el)) return true;
      if (el === last) return false;
    }
    return false;
  };
  const unreachable = [];
  for (const link of document.querySelectorAll('a[href], area[href], iframe, frame')) {
    const r = link.getBoundingClientRect();
    if (r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight) continue;
    let top = link;
    while (top.offsetParent) top = top.offsetParent;
    const fixed = getComputedStyle(top).position === 'fixed';
    const off = r.right + scrollX <= 0 || r.bottom + scrollY <= 0
      || r.left + scrollX >= reachX || r.top + scrollY >= reachY;
    if (fixed ? !scrolledUpTo(link, top) : off && !scrolledUpTo(link, null)) {
      unreachable.push([r.x, r.y, r.width, r.height].map(Math.round));
    }
  }
  return { unreachable };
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
    unreachable = _boxes(cast(dict[str, object], raw).get("unreachable"))
    if unreachable is None:
        return snapshot
    return dataclasses.replace(snapshot, unreachable_links=unreachable)


async def with_link_reach(page: Page, snapshot: RawSnapshot) -> RawSnapshot:
    """``snapshot`` with where the page's links can be reached; unchanged when unreadable."""
    try:
        raw = cast(object, await page.evaluate(_REACH_SCRIPT))
    except PlaywrightError:
        return snapshot
    return reach_from(raw, snapshot)
