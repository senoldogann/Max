"""Search results read from DuckDuckGo's lite page, without a browser (task 351).

Pure: the page is text in, hits out. The lite page needs no key and no
JavaScript; each result is a ``result-link`` anchor followed by a
``result-snippet`` cell. An anchor's address is DuckDuckGo's redirect
(``//duckduckgo.com/l/?uddg=<address>``), so the real address is decoded
from it. A hit whose address is not public http or https, names a local
host or a non-public IP address (judged in every ASCII form web_fetch or
a browser folds it to), points back at DuckDuckGo itself (an ad's click
tracker, judged in the same folded forms), carries a username, a password
or a backslash, or carries a control character, whitespace or invisible
formatting character (which could forge extra lines or read as a different
address in the listing), is dropped.
"""

import re
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import SplitResult, parse_qs, urlencode, urlsplit

from maxd.net.addresses import ascii_hosts, host_name_problem, host_problem

LITE_ENDPOINT = "https://lite.duckduckgo.com/lite/"
#: At most this many hits are kept from one page.
MAX_HITS = 10
MAX_TITLE_CHARS = 200
MAX_SNIPPET_CHARS = 400
MAX_ADDRESS_CHARS = 500

_SPACES = re.compile(r"\s+")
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


def _unsafe_address(text: str) -> bool:
    """Whether ``text`` carries a character that bends the listing.

    A control character or whitespace can forge extra lines (``urlsplit``
    drops newlines silently, so the address would pass the checks and break
    the listing's lines). An invisible formatting character (a bidi override
    such as U+202E, a zero-width space, a soft hyphen) is not shown, so the
    listing would read as a different address than the one followed
    (review-525-r2 finding 2). Control and invisible formatting characters
    are category C in Unicode; whitespace is any space.
    """
    return any(char.isspace() or unicodedata.category(char)[0] == "C" for char in text)


def result_address(href: str) -> str | None:
    """The public address a result anchor leads to, or ``None`` when it has none."""
    try:
        parts = urlsplit(href)
        if _own_host(parts.hostname or ""):
            targets = parse_qs(parts.query).get("uddg", [])
            if len(targets) != 1:
                return None
            href = targets[0]
            parts = urlsplit(href)
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or _own_host(host):
        return None
    if len(href) > MAX_ADDRESS_CHARS or _unsafe_address(href) or _bent_authority(parts):
        return None
    return href if _public_host(host) else None


def _bent_authority(parts: SplitResult) -> bool:
    """Whether the address carries a username or password, or a backslash.

    web_fetch refuses an address with credentials, so a hit with one is
    not one it could read. A browser reads ``\\`` as ``/`` in an http(s)
    address, so ``http://127.0.0.1\\@evil.com/`` leads to 127.0.0.1 while
    ``urlsplit`` reads its host as ``evil.com`` (review-624 finding 2).
    """
    if parts.username is not None or parts.password is not None:
        return True
    return "\\" in parts.netloc or "\\" in parts.path


def _folded(host: str) -> frozenset[str] | None:
    """The ASCII names web_fetch and a browser fold ``host`` to, or ``None`` when either fails."""
    try:
        return ascii_hosts(host)
    except UnicodeError:
        return None


def _own_host(host: str) -> bool:
    """Whether ``host``, in any folded form, is DuckDuckGo itself.

    A fullwidth or ideographic-dot spelling of ``duckduckgo.com`` opens its
    redirect too (review-553 finding 3).
    """
    names = _folded(host)
    return names is not None and not names.isdisjoint(_OWN_HOSTS)


def _public_host(host: str) -> bool:
    """Whether ``host`` names neither a local host nor a non-public address.

    The host is judged in every ASCII form web_fetch or a browser folds it
    to, so a fullwidth, circled or segmented spelling of a loopback or local
    name reads as the name it is (review-624 finding 1, review-553 finding 1);
    a host either fold refuses is dropped. A local name (``localhost``,
    ``.local``, ``.internal``) or a non-public IP address (loopback, private,
    link-local, metadata) is no search hit: the model must never see it as
    one (review-525-r2 finding 1).
    """
    names = _folded(host)
    return names is not None and all(
        host_name_problem(name) is None and host_problem(name) is None for name in names
    )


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
