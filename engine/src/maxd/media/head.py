"""The picture a page names in its head: ``og:image``, ``twitter:image``, JSON-LD.

Product pages put a picture address in the head, and the model reads pages
through aria snapshots that carry none (task 626). This parser reads at most
:data:`MAX_HTML_CHARS` of a page, stops at the end of the head (its closing
tag or the start of the body), and takes the first usable address in the
order the note names: Open Graph, then Twitter, then a JSON-LD ``Product``
image. A relative address is resolved against the page's own URL.

The parser is pure and reads a page's own text as data: malformed markup,
malformed JSON and an address that is not ``http(s)`` give ``None``, never an
exception.
"""

from html.parser import HTMLParser
from json import loads
from typing import cast
from urllib.parse import urljoin, urlsplit

#: The most of a page this parser reads; the fetch caps the body at the same size.
MAX_HTML_CHARS = 512 * 1024
#: The most of one JSON-LD block this parser reads.
MAX_JSON_LD_CHARS = 64 * 1024
#: How deep a JSON-LD graph may nest before this parser stops walking it.
MAX_JSON_DEPTH = 12

_OG_KEYS = frozenset({"og:image", "og:image:url"})
_TWITTER_KEYS = frozenset({"twitter:image", "twitter:image:src"})
_SCHEMES = frozenset({"http", "https"})
_JSON_LD = "application/ld+json"
#: Where a JSON-LD graph puts the objects it describes.
_GRAPH_KEYS = ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement", "item")


class _HeadParser(HTMLParser):
    """Collects the head's meta addresses and JSON-LD blocks; nothing else."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.og: str | None = None
        self.twitter: str | None = None
        self.scripts: list[str] = []
        self._in_head = True
        self._script: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._in_head:
            return
        if tag == "body":
            self._in_head = False
        elif tag == "meta":
            self._meta(dict(attrs))
        elif tag == "script" and (dict(attrs).get("type") or "").strip().lower() == _JSON_LD:
            self._script = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._in_head and tag == "meta":
            self._meta(dict(attrs))

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self._in_head = False
        elif tag == "script" and self._script is not None:
            text = "".join(self._script).strip()
            if text:
                self.scripts.append(text[:MAX_JSON_LD_CHARS])
            self._script = None

    def handle_data(self, data: str) -> None:
        if self._script is not None and self._in_head:
            self._script.append(data)

    def _meta(self, attrs: dict[str, str | None]) -> None:
        content = (attrs.get("content") or "").strip()
        if not content:
            return
        key = (attrs.get("property") or attrs.get("name") or "").strip().lower()
        if key in _OG_KEYS and self.og is None:
            self.og = content
        elif key in _TWITTER_KEYS and self.twitter is None:
            self.twitter = content


def _absolute(page_url: str, value: str) -> str | None:
    """``value`` as an absolute http(s) address, or ``None`` when it is not one."""
    try:
        joined = urljoin(page_url, value.strip())
        parts = urlsplit(joined)
    except ValueError:
        return None
    if parts.scheme not in _SCHEMES or not parts.hostname:
        return None
    return joined


def _image_value(value: object) -> str | None:
    """The first address in a JSON-LD ``image``: a string, a list or an object."""
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        for item in cast("list[object]", value):
            found = _image_value(item)
            if found:
                return found
        return None
    if isinstance(value, dict):
        mapping = cast("dict[str, object]", value)
        for key in ("url", "contentUrl", "image"):
            found = _image_value(mapping.get(key))
            if found:
                return found
    return None


def _product_image(node: object, depth: int = 0) -> str | None:
    """The image of the first JSON-LD ``Product`` in ``node``, walking its graph."""
    if depth > MAX_JSON_DEPTH:
        return None
    if isinstance(node, list):
        for item in cast("list[object]", node):
            found = _product_image(item, depth + 1)
            if found:
                return found
        return None
    if not isinstance(node, dict):
        return None
    mapping = cast("dict[str, object]", node)
    kind = mapping.get("@type")
    kinds = cast("list[object]", kind) if isinstance(kind, list) else [kind]
    if any(isinstance(item, str) and item.lower() == "product" for item in kinds):
        found = _image_value(mapping.get("image"))
        if found:
            return found
    for key in _GRAPH_KEYS:
        if key in mapping:
            found = _product_image(mapping[key], depth + 1)
            if found:
                return found
    return None


def _script_image(text: str) -> str | None:
    """The Product image a JSON-LD block names, or ``None``."""
    try:
        payload: object = loads(text)
    except (ValueError, RecursionError):
        return None
    return _product_image(payload)


def image_from_html(html: str, page_url: str) -> str | None:
    """The first usable picture address in ``html``'s head, else ``None``.

    The order is Open Graph, Twitter, then a JSON-LD ``Product`` image. A
    candidate that does not resolve to an http(s) address is skipped, so a
    later one still gets its chance.
    """
    parser = _HeadParser()
    try:
        parser.feed(html[:MAX_HTML_CHARS])
        parser.close()
    except Exception:
        # A page's own malformed markup is data; it never fails a card.
        pass
    for candidate in (parser.og, parser.twitter):
        if candidate:
            address = _absolute(page_url, candidate)
            if address:
                return address
    for script in parser.scripts:
        found = _script_image(script)
        if found:
            address = _absolute(page_url, found)
            if address:
                return address
    return None
