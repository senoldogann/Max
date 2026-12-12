"""HTML as readable text, and the page's main region apart from its furniture.

Ported from Dot's ``src/dotagent/web/text.py`` (f220a1e) and cut down to what
``web_fetch`` needs: headings, paragraphs, list items, table rows, code
blocks and the address of a link. Scripts, styles, navigation, side bars,
footers and dialogs never reach the model, and the text inside
``<main>``/``<article>`` is kept apart so a page with a main region can be
read as that region alone.

The page is data: nothing here follows a link, runs a script or trusts a
tag's own words.
"""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

_SKIPPED_TAGS: frozenset[str] = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "iframe",
        "object",
        "embed",
        "select",
        "option",
        "textarea",
        "button",
        "dialog",
        "nav",
        "footer",
        "aside",
        "audio",
        "video",
        "map",
        "head",
    }
)
_SKIPPED_ROLES: frozenset[str] = frozenset(
    {"navigation", "contentinfo", "complementary", "search", "dialog", "alertdialog", "menu"}
)
_BLOCK_TAGS: frozenset[str] = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "main",
        "header",
        "blockquote",
        "figure",
        "figcaption",
        "address",
        "details",
        "summary",
        "fieldset",
        "dl",
        "dt",
        "dd",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "caption",
        "form",
        "ul",
        "ol",
        "pre",
        "hr",
    }
)
_HEADING_TAGS: frozenset[str] = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_LINE_TAGS: frozenset[str] = frozenset({"tr"})
_CELL_TAGS: frozenset[str] = frozenset({"td", "th"})
_MAIN_TAGS: frozenset[str] = frozenset({"main", "article"})
_UNUSABLE_LINKS: tuple[str, ...] = (
    "#",
    "javascript:",
    "data:",
    "tel:",
    "sms:",
    "about:",
    "vbscript:",
)
_LINK_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_MAX_LINK_CHARS = 500
_MAX_DESCRIPTION_CHARS = 400
_MAX_TITLE_CHARS = 300
_MIN_MAIN_CHARS = 500
_MIN_MAIN_SHARE = 0.2
_SPACES: re.Pattern[str] = re.compile(r"\s+")
_INVISIBLE: re.Pattern[str] = re.compile(
    "[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]"
)
_HIDDEN_STYLE: re.Pattern[str] = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class ReadablePage:
    """A page as text: its title, its description, all its readable text and its main region."""

    title: str
    description: str
    text: str
    main: str


@dataclass
class _Blocks:
    """Lines of text, each with whether the next line sits right under it (a list item, a row)."""

    lines: list[tuple[str, bool]] = field(default_factory=list)

    def add(self, text: str, tight: bool) -> None:
        cleaned = text.strip()
        if cleaned:
            self.lines.append((cleaned, tight))

    def joined(self) -> str:
        parts: list[str] = []
        previous_tight = False
        for index, (text, tight) in enumerate(self.lines):
            if index:
                parts.append("\n" if tight or previous_tight else "\n\n")
            parts.append(text)
            previous_tight = tight
        return "".join(parts).strip()


class _Reader(HTMLParser):
    """Collects a page's readable lines, and the lines inside its main region."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base = base_url
        # The elements whose content is furniture: it is skipped until each of
        # them closes, so a hidden paragraph does not silence the page after it.
        self._skipped: list[str] = []
        self._main = 0
        self._pre = 0
        self._line: list[str] = []
        self._blocks = _Blocks()
        self._main_blocks = _Blocks()
        self._title: list[str] = []
        self._in_title = False
        self._description = ""
        self._anchor: str | None = None
        self._anchor_words = False

    # -- reading -------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {name: value or "" for name, value in attrs}
        if tag == "title":
            self._in_title = True
            return
        if tag == "meta":
            self._meta(attributes)
            return
        if self._is_furniture(tag, attributes):
            self._skipped.append(tag)
            return
        if self._skipped:
            return
        if tag in _MAIN_TAGS or attributes.get("role", "").lower() == "main":
            self._main += 1
        if tag == "a" and "href" in attributes:
            self._anchor = _usable_link(self._base, attributes["href"])
            self._anchor_words = False
        if tag == "li":
            self._flush(tight=True)
            self._write("- ", None)
            return
        if tag in _CELL_TAGS:
            self._write(" | ", None)
            return
        if tag in _LINE_TAGS:
            self._flush(tight=True)
            return
        if tag == "br":
            self._flush(tight=True)
            return
        if tag in _HEADING_TAGS:
            self._flush(tight=False)
            self._write("#" * int(tag[1]) + " ", None)
            return
        if tag == "pre":
            self._flush(tight=False)
            self._pre += 1
            return
        if tag in _BLOCK_TAGS:
            self._flush(tight=False)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
            return
        if self._skipped:
            if tag == self._skipped[-1]:
                self._skipped.pop()
            return
        if tag == "a":
            if self._anchor is not None and self._anchor_words:
                self._write(f" ({self._anchor})", None)
            self._anchor = None
            return
        if tag == "pre":
            self._pre = max(0, self._pre - 1)
            self._flush(tight=False)
            return
        if tag in _MAIN_TAGS:
            self._flush(tight=False)
            self._main = max(0, self._main - 1)
            return
        if tag in _HEADING_TAGS or tag in _BLOCK_TAGS or tag in _LINE_TAGS:
            self._flush(tight=tag in _LINE_TAGS)

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title.append(data)
            return
        if self._skipped:
            return
        self._write(data, self._anchor)

    # -- writing -------------------------------------------------------

    def _meta(self, attributes: dict[str, str]) -> None:
        if attributes.get("name", "").lower() != "description":
            return
        description = " ".join(attributes.get("content", "").split())
        self._description = description[:_MAX_DESCRIPTION_CHARS]

    def _is_furniture(self, tag: str, attributes: dict[str, str]) -> bool:
        role = attributes.get("role", "").lower().partition(" ")[0]
        hidden = (
            "hidden" in attributes
            or attributes.get("aria-hidden", "").lower() == "true"
            or _HIDDEN_STYLE.search(attributes.get("style", "")) is not None
        )
        return tag in _SKIPPED_TAGS or hidden or role in _SKIPPED_ROLES

    def _write(self, raw: str, anchor: str | None) -> None:
        """Add words to the current line; ``anchor`` marks that a link's text is being written."""
        visible = _INVISIBLE.sub("", raw)
        text = visible if self._pre else " ".join(visible.split())
        if not text:
            return
        if self._line and not self._line[-1].endswith(" "):
            self._line.append(" ")
        self._line.append(text)
        if anchor is not None and text.strip():
            self._anchor_words = True

    def _flush(self, tight: bool) -> None:
        text = "".join(self._line)
        self._line = []
        if not text.strip():
            return
        self._blocks.add(text, tight)
        if self._main:
            self._main_blocks.add(text, tight)

    # -- result --------------------------------------------------------

    def page(self) -> ReadablePage:
        self._flush(tight=False)
        # A title is the page's own words, so it is capped where it is built:
        # a hostile page cannot hand the model a paragraph as a heading.
        title = _SPACES.sub(" ", "".join(self._title)).strip()[:_MAX_TITLE_CHARS]
        return ReadablePage(
            title=title,
            description=self._description,
            text=self._blocks.joined(),
            main=self._main_blocks.joined(),
        )


def _usable_link(base: str, target: str) -> str | None:
    """The absolute address of a link, or ``None`` for an anchor, a script or a bad target."""
    cleaned = target.strip()
    if not cleaned or cleaned.lower().startswith(_UNUSABLE_LINKS):
        return None
    try:
        absolute = urljoin(base, cleaned)
        scheme = urlsplit(absolute).scheme
    except ValueError:
        return None
    return absolute if scheme in _LINK_SCHEMES and len(absolute) <= _MAX_LINK_CHARS else None


def readable_text(html: str, base_url: str) -> ReadablePage:
    """``html`` as headings, paragraphs, list items, table rows and links."""
    reader = _Reader(base_url)
    reader.feed(html)
    reader.close()
    return reader.page()


def main_region(page: ReadablePage) -> str:
    """The page's main text when it is a real region of the page, else all of its text.

    A main region is used only when it is at least :data:`_MIN_MAIN_CHARS`
    long and a fifth of the page: a page that wraps a single sentence in
    ``<article>`` is read whole, or its navigation would become the read.
    """
    if len(page.main) < _MIN_MAIN_CHARS:
        return page.text
    if len(page.main) < len(page.text) * _MIN_MAIN_SHARE:
        return page.text
    return page.main
