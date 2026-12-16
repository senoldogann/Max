"""A site's own icon, for a card whose page names no picture (task 882).

Read from the head's ``<link>`` tags, best first: ``apple-touch-icon``, then
``icon`` links the media store can hold (never SVG, a script host, nor
``.ico``, not a stored type). Pure: the page's text is data, and malformed
markup gives fewer icons, never an exception. No favicon service is asked.
"""

from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

#: The most icon addresses one page may name; each one is a fetch.
MAX_ICONS = 3
MAX_HTML_CHARS = 512 * 1024

_TOUCH_RELS = frozenset({"apple-touch-icon", "apple-touch-icon-precomposed"})
_ICON_RELS = frozenset({"icon"})
_REFUSED_TYPES = frozenset({"image/svg+xml", "image/x-icon", "image/vnd.microsoft.icon"})
_REFUSED_SUFFIXES = (".svg", ".svgz", ".ico")
_SCHEMES = frozenset({"http", "https"})


@dataclass(frozen=True, slots=True)
class IconLink:
    """One icon link: its address as written, whether it is a touch icon, its size."""

    href: str
    touch: bool
    size: int


class _LinkParser(HTMLParser):
    """Collects the head's icon links and its ``<base>``; nothing else."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[IconLink] = []
        self.base: str | None = None
        self._in_head = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._in_head:
            return
        if tag == "body":
            self._in_head = False
        elif tag == "base" and self.base is None:
            self.base = (dict(attrs).get("href") or "").strip() or None
        elif tag == "link":
            self._link(dict(attrs))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self._in_head = False

    def _link(self, attrs: dict[str, str | None]) -> None:
        href = (attrs.get("href") or "").strip()
        rels = frozenset((attrs.get("rel") or "").lower().split())
        kind = (attrs.get("type") or "").strip().lower()
        if not href or kind in _REFUSED_TYPES:
            return
        if urlsplit(href).path.lower().endswith(_REFUSED_SUFFIXES):
            return
        touch = bool(rels & _TOUCH_RELS)
        if touch or rels & _ICON_RELS:
            self.links.append(IconLink(href, touch, largest_size(attrs.get("sizes") or "")))


def largest_size(sizes: str) -> int:
    """The largest edge a ``sizes`` attribute names (``"32x32 180x180"`` → 180), else 0."""
    best = 0
    for token in sizes.lower().split():
        width, _, height = token.partition("x")
        if width.isdigit() and height.isdigit():
            best = max(best, min(int(width), int(height)))
    return best


def ranked_icons(links: list[IconLink]) -> list[IconLink]:
    """Touch icons first, then the rest; the larger first within each, page order on a tie."""
    return sorted(links, key=lambda link: (not link.touch, -link.size))


def _absolute(page_url: str, value: str) -> str | None:
    """``value`` as an absolute http(s) address, or ``None`` when it is not one."""
    try:
        joined = urljoin(page_url, value)
        parts = urlsplit(joined)
    except ValueError:
        return None
    if parts.scheme not in _SCHEMES or not parts.hostname or len(joined) > 2048:
        return None
    return joined


def icons_from_html(html: str, page_url: str) -> list[str]:
    """The icon addresses ``html`` names, best first, at most :data:`MAX_ICONS`."""
    parser = _LinkParser()
    try:
        parser.feed(html[:MAX_HTML_CHARS])
        parser.close()
    except Exception:
        # A page's own malformed markup is data; it never fails a card.
        pass
    base = _absolute(page_url, parser.base) if parser.base else None
    found: list[str] = []
    for link in ranked_icons(parser.links):
        address = _absolute(base or page_url, link.href)
        if address and address not in found:
            found.append(address)
    return found[:MAX_ICONS]


def default_touch_icon(page_url: str) -> str | None:
    """``/apple-touch-icon.png`` at the page's own origin, or ``None`` for a bad address."""
    try:
        parts = urlsplit(page_url)
    except ValueError:
        return None
    if parts.scheme not in _SCHEMES or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.netloc}/apple-touch-icon.png"
