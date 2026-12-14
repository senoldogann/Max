"""Search results read from DuckDuckGo's lite page, without a browser (task 351).

Pure: the page is text in, hits out. The lite page needs no key and no
JavaScript; each result is a ``result-link`` anchor followed by a
``result-snippet`` cell. An anchor's address is DuckDuckGo's redirect
(``//duckduckgo.com/l/?uddg=<address>``), so the real address is decoded
from it. A hit whose address is not public http or https, points back at
DuckDuckGo itself (an ad's click tracker), or carries a control character or
whitespace (which could forge extra lines in the listing), is dropped.
"""

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit

LITE_ENDPOINT = "https://lite.duckduckgo.com/lite/"
#: At most this many hits are kept from one page.
MAX_HITS = 10
MAX_TITLE_CHARS = 200
MAX_SNIPPET_CHARS = 400
MAX_ADDRESS_CHARS = 500

_SPACES = re.compile(r"\s+")
#: A control character or whitespace: ``urlsplit`` drops newlines silently, so an
#: address carrying one would pass the checks and break the listing's lines.
_UNSAFE_ADDRESS = re.compile(r"[\x00-\x20\x7f\s]")
_OWN_HOSTS = frozenset({"duckduckgo.com", "lite.duckduckgo.com", "html.duckduckgo.com"})
#: Words only DuckDuckGo's bot check page carries, never a result page.
_CHALLENGE_MARKERS = ("anomaly-modal", "anomaly.js", "challenge-form")


@dataclass(frozen=True, slots=True)
class SearchHit:
    title: str
    url: str
    snippet: str


def lite_search_url(query: str) -> str:
    """The lite page's address for ``query``."""
    return f"{LITE_ENDPOINT}?{urlencode({'q': query})}"


def _cut(text: str, limit: int) -> str:
    squeezed = _SPACES.sub(" ", text).strip()
    return squeezed if len(squeezed) <= limit else squeezed[: limit - 1].rstrip() + "…"


def result_address(href: str) -> str | None:
    """The public address a result anchor leads to, or ``None`` when it has none."""
    try:
        parts = urlsplit(href)
        if (parts.hostname or "") in _OWN_HOSTS:
            targets = parse_qs(parts.query).get("uddg", [])
            if len(targets) != 1:
                return None
            href = targets[0]
            parts = urlsplit(href)
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or host in _OWN_HOSTS:
        return None
    if len(href) > MAX_ADDRESS_CHARS or _UNSAFE_ADDRESS.search(href):
        return None
    return href


def _class_names(attrs: list[tuple[str, str | None]]) -> frozenset[str]:
    for name, value in attrs:
        if name == "class" and value:
            return frozenset(value.split())
    return frozenset()


def _href(attrs: list[tuple[str, str | None]]) -> str:
    for name, value in attrs:
        if name == "href" and value:
            return value
    return ""


class _LiteParser(HTMLParser):
    """Collects (address, title, snippet) triples in page order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._open: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._open is not None:
            return
        names = _class_names(attrs)
        if tag == "a" and "result-link" in names:
            self.rows.append([_href(attrs), "", ""])
            self._open, self._text = "a", []
        elif tag == "td" and "result-snippet" in names and self.rows and not self.rows[-1][2]:
            self._open, self._text = "td", []

    def handle_endtag(self, tag: str) -> None:
        if tag != self._open:
            return
        slot = 1 if tag == "a" else 2
        self.rows[-1][slot] = "".join(self._text)
        self._open = None

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._text.append(data)


def is_challenge(page: str) -> bool:
    """Whether ``page`` is the engine's bot check instead of a result page."""
    return any(marker in page for marker in _CHALLENGE_MARKERS)


def parse_lite_results(page: str) -> tuple[SearchHit, ...]:
    """The hits on one lite result page, in order, at most :data:`MAX_HITS`."""
    parser = _LiteParser()
    parser.feed(page)
    parser.close()
    hits: list[SearchHit] = []
    for href, title, snippet in parser.rows:
        address = result_address(href)
        name = _cut(title, MAX_TITLE_CHARS)
        if address is None or not name:
            continue
        hits.append(SearchHit(name, address, _cut(snippet, MAX_SNIPPET_CHARS)))
        if len(hits) == MAX_HITS:
            break
    return tuple(hits)


def format_hits(hits: tuple[SearchHit, ...]) -> str:
    """The hits as a numbered list: title, address, then the snippet when there is one."""
    blocks: list[str] = []
    for number, hit in enumerate(hits, start=1):
        lines = [f"{number}. {hit.title}", f"   {hit.url}"]
        if hit.snippet:
            lines.append(f"   {hit.snippet}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
