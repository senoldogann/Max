"""HTML as readable text, and the page's main region apart from its furniture.

Ported from Dot's ``src/dotagent/web/text.py`` (f220a1e) and cut down to what
``web_fetch`` needs. The reader drops what the markup itself hides (the
``hidden`` attribute, ``aria-hidden``, inline ``display:none`` and
``visibility:hidden``/``collapse``, furniture tags), as ``html.parser``
reads it; parser and CSS tricks and tag-soup corners of the tree builder
(adoption agency, where foster-parented content is placed, frameset, nested
foreign content) are not covered.
Hiding by a stylesheet class or by script is not seen either, so this is a
cleaner of page furniture and not the defence against injected instructions
(conversation taint is). The page is data: nothing here follows a link, runs
a script or trusts a tag's own words.
"""

import re
from html.parser import HTMLParser

from maxd.web import html_rules as _rules
from maxd.web.html_stack import StackMixin
from maxd.web.page import Blocks as _Blocks
from maxd.web.page import ReadablePage, main_region
from maxd.web.page import usable_link as _usable_link

__all__ = ["ReadablePage", "main_region", "readable_text"]

_MAX_DESCRIPTION_CHARS = 400
_MAX_TITLE_CHARS = 300
_SPACES: re.Pattern[str] = re.compile(r"\s+")
_INVISIBLE: re.Pattern[str] = re.compile(
    "[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]"
)
_HIDDEN_STYLE: re.Pattern[str] = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)", re.IGNORECASE
)
_RAW_TAGS = {"script", "style", "xmp", "iframe", "noembed", "noframes", "title", "textarea"}
_SELECT_ALLOWED = {"option", "optgroup", "script", "template", "hr", "select"}


class _Reader(StackMixin, HTMLParser):
    """Collects a page's readable lines, and the lines inside its main region."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base = base_url
        self._init_stack()
        self._line: list[str] = []
        self._blocks = _Blocks()
        self._main_blocks = _Blocks()
        self._title: list[str] = []
        self._description = ""
        self._anchor: str | None = None
        self._anchor_words = False

    def set_cdata_mode(self, elem: str, *, escapable: bool = False) -> None:
        # html.parser enters raw-text mode after the start handler; in
        # foreign content those are ordinary elements, so refuse there.
        if elem != "noscript" and (self._suppress_cdata or self._foreign_root() is not None):
            return
        super().set_cdata_mode(elem, escapable=escapable)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A browser ignores the slash on a non-void HTML element, so
        # ``<div hidden/>`` opens a hidden div. In foreign content the
        # slash is acknowledged: ``<svg hidden/>`` hides nothing after it.
        foreign = tag in {"svg", "math"} or (
            tag not in _rules.BREAKOUT_TAGS and self._foreign_root() is not None
        )
        self.handle_starttag(tag, attrs)
        if foreign:
            self.handle_endtag(tag)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._plaintext:
            return
        # Refuse raw-text mode unless this is an allowed raw-text element:
        # an ignored iframe/style inside a select must not swallow the page.
        self._suppress_cdata = True
        attributes: dict[str, str] = {}
        for name, value in attrs:  # duplicate attributes: the first wins
            attributes.setdefault(name, value or "")
        if not self._prepare_start(tag, attributes):
            return
        self._break_out_of_foreign(tag, attributes)
        if self._foreign_root() is None:  # a foreign start tag implies no end tags
            self._apply_implied_end(tag)
        furniture = self._is_furniture(tag, attributes)
        annotation_html = tag == "annotation-xml" and attributes.get("encoding", "").lower() in {
            "text/html",
            "application/xhtml+xml",
        }
        hidden_formatting = furniture and tag in _rules.FORMATTING_TAGS
        if self._skipping():
            self._push(
                tag, skip=True, hidden_formatting=hidden_formatting, annotation_html=annotation_html
            )
            return
        if tag in _rules.FLUSH_START_TAGS:
            self._flush(tight=tag in {"br", "li", "tr"})
        index = self._push(
            tag,
            skip=furniture,
            hidden_formatting=hidden_formatting,
            annotation_html=annotation_html,
        )
        if furniture:
            if index is not None:
                self._skip_at = index
            return
        self._start_visible(tag, attributes, index)

    def _prepare_start(self, tag: str, attributes: dict[str, str]) -> bool:
        """Handle or ignore special start tags; ``False`` means do not push."""
        if tag in {"html", "body"} and self._is_furniture(tag, attributes):
            # A repeated html/body start tag's attributes merge onto the one
            # element, so a hidden one hides the whole page, read text too.
            self._blocks = _Blocks()
            self._main_blocks = _Blocks()
            self._line = []
            self._title = []
            self._description = ""
            self._hide_rest = True
            return False
        if self._hide_rest:
            return False
        if tag not in _rules.HEAD_TAGS:
            self._close_head(tag)
        if tag == "title":
            self._start_title(attributes)
            return False
        if tag == "meta":
            self._break_out_of_foreign(tag, attributes)
            if self._head_or_visible():
                self._meta(attributes)
            return False
        if (
            tag in _rules.TABLE_PART_TAGS
            and not self._open["table"]
            and self._foreign_root() is None
        ):
            return False  # a table part outside a table is ignored
        if not self._select_start(tag):
            return False
        if tag == "form" and self._open["form"]:
            return False  # a nested form start tag is ignored
        return self._raw_text_start(tag, attributes)

    def _select_start(self, tag: str) -> bool:
        """Apply the in-select rules; ``False`` means the start tag is ignored."""
        if not self._open["select"]:
            return True
        if tag in {"input", "keygen", "textarea", "select"}:
            # These pop an open select; input/keygen/textarea are reprocessed,
            # a nested select start tag acts as its end tag.
            index = self._innermost("select")
            if index is not None:
                self._pop_through(index, cause=tag)
            return tag != "select"
        return tag in _SELECT_ALLOWED or self._foreign_root() is not None

    def _raw_text_start(self, tag: str, attributes: dict[str, str]) -> bool:
        """Enter raw-text mode where a browser does; ``False`` for plaintext."""
        if tag in _RAW_TAGS and (tag in {"script", "style"} or self._foreign_root() is None):
            self._suppress_cdata = False
            self.set_cdata_mode(tag, escapable=tag in {"title", "textarea"})
        if tag == "noscript" and self._foreign_root() is None:
            # With scripting on, noscript content is raw text: a ``</div>``
            # inside it cannot close a hidden element.
            self.set_cdata_mode("noscript")
        if tag == "plaintext":
            self._plaintext = True
            if self._skipping() or self._is_furniture(tag, attributes):
                self._hide_rest = True
            return False
        return True

    def _start_visible(self, tag: str, attributes: dict[str, str], index: int | None) -> None:
        if (
            index is not None
            and self._main_at is None
            and (tag in _rules.MAIN_TAGS or attributes.get("role", "").lower() == "main")
        ):
            self._main_at = index
        if tag == "a" and "href" in attributes and index is not None:
            self._anchor = _usable_link(self._base, attributes["href"])
            self._anchor_at = index
            self._anchor_words = False
        elif tag == "li":
            self._write("- ", None)
        elif tag in _rules.CELL_TAGS:
            self._write(" | ", None)
        elif tag in _rules.HEADING_TAGS:
            self._write("#" * int(tag[1]) + " ", None)
        elif tag == "pre" and index is not None and self._pre_at is None:
            self._pre_at = index

    def handle_endtag(self, tag: str) -> None:
        index = self._end_index(tag)
        if index is None:
            return
        if not self._skipping() or (self._skip_at is not None and index <= self._skip_at):
            self._close_anchor(index)
            if tag in _rules.FLUSH_END_TAGS:
                self._flush(tight=tag in {"li", "tr"})
        self._pop_through(index, cause=tag)

    def _end_index(self, tag: str) -> int | None:
        """The stack index an end tag closes, or ``None`` when it is ignored."""
        if self._plaintext or self._hide_rest:
            return None
        if tag in _rules.VOID_TAGS and not self._open[tag]:
            return None
        if tag in {"body", "html"}:
            self._flush(tight=False)  # these pop nothing; text stays in the open element
            return None
        if self._overflow_depth:
            self._close_overflow(tag)
            return None
        if tag in {"option", "optgroup"}:
            self._close_option(tag)
            return None
        if tag == "form" and self._stack[-1:] != [tag]:
            return None  # unclosed elements inside keep a form open
        index = self._innermost(tag)
        if tag in _rules.HEADING_TAGS:  # a heading end tag closes any heading
            headings = [
                at for name in _rules.HEADING_TAGS if (at := self._innermost(name)) is not None
            ]
            index = max(headings) if headings else None
        if index is None or not self._end_in_scope(tag, index):
            return None
        return index

    def _end_in_scope(self, tag: str, index: int) -> bool:
        """Whether an end tag may pop through the elements above its element."""
        if tag in {"svg", "math"} and self._namespace[index] != "html":
            # A foreign end tag walks down to its element, unless it meets
            # an HTML element first (then it is an ignored HTML end tag):
            # an open annotation-xml or SVG title does not block the end
            # tag of its own math/svg.
            return not (self._html_at and self._html_at[-1] > index)
        foreign = self._foreign_root()
        if foreign is not None and index > foreign and index != len(self._stack) - 1:
            return False  # a foreign element's end tag closes only itself
        if tag == "template" and self._namespace[index] == "html":
            return True  # </template> pops through whatever is open inside it
        if tag in _rules.TABLE_PART_TAGS or tag == "table":
            stopped = self._boundary_above(index, "table")
        elif tag == "p":
            stopped = self._boundary_above(index, "scope") or self._plain_above(
                index, frozenset({"button"})
            )
        elif tag == "li":
            stopped = self._boundary_above(index, "scope") or self._plain_above(
                index, frozenset({"ol", "ul"})
            )
        else:
            stopped = self._boundary_above(index, "scope")
        if stopped:
            return False  # out of scope: ``</div>`` in a cell closes no outer div
        if tag in _rules.SPECIFIC_END_TAGS or not (
            self._special_at and self._special_at[-1] > index
        ):
            return True
        # A generic end tag cannot pop through a special element, except a
        # formatting end tag inside foreign content (``</a>`` in an ``svg``).
        return (
            tag in _rules.FORMATTING_TAGS
            and foreign is not None
            and index < foreign
            and not self._special_between(index, foreign)
        )

    def handle_data(self, data: str) -> None:
        if self._title_at is not None:
            self._title.append(data)
            return
        if self._skipping():
            return
        self._write(data, self._anchor if self._anchor_at is not None else None)

    def _close_anchor(self, index: int) -> None:
        # An anchor closed by a pop through ``index`` still shows its address.
        if (
            self._anchor_at is not None
            and index <= self._anchor_at
            and self._anchor
            and self._anchor_words
        ):
            self._write(f" ({self._anchor})", None)

    def _head_or_visible(self) -> bool:
        """Whether a title or meta here is the page's own, not a skipped region's.

        The ``head`` is furniture, but its title and description are the
        page's; a title inside anything else skipped (an ``svg``, a hidden
        element, a template) is not.
        """
        if self._foreign_root() is not None or self._open["template"] or self._open["select"]:
            return False
        if self._skip_at is None and not self._overflow_skip:
            return True
        return self._stack[-1:] == ["head"] and self._skip_at == len(self._stack) - 1

    def _start_title(self, attributes: dict[str, str]) -> None:
        if self._foreign_root() is None:
            self._suppress_cdata = False
            self.set_cdata_mode("title", escapable=True)
        own = self._title_at is None and self._head_or_visible() and not self._is_hidden(attributes)
        index = self._push("title", skip=True, hidden_formatting=False, annotation_html=False)
        if index is None:
            pass  # a title past the cap is never the page's, and its text stays hidden
        elif own:
            self._title_at = index
        elif self._skip_at is None:
            self._skip_at = index

    # -- writing -------------------------------------------------------

    def _meta(self, attributes: dict[str, str]) -> None:
        if attributes.get("name", "").lower() != "description":
            return
        description = " ".join(attributes.get("content", "").split())
        self._description = description[:_MAX_DESCRIPTION_CHARS]

    def _is_hidden(self, attributes: dict[str, str]) -> bool:
        return (
            "hidden" in attributes
            or attributes.get("aria-hidden", "").lower() == "true"
            or _HIDDEN_STYLE.search(attributes.get("style", "")) is not None
        )

    def _is_furniture(self, tag: str, attributes: dict[str, str]) -> bool:
        role = attributes.get("role", "").lower().partition(" ")[0]
        return (
            tag in _rules.SKIPPED_TAGS
            or self._is_hidden(attributes)
            or role in _rules.SKIPPED_ROLES
        )

    def _write(self, raw: str, anchor: str | None) -> None:
        """Add words to the current line; ``anchor`` marks that a link's text is being written."""
        visible = _INVISIBLE.sub("", raw)
        text = visible if self._pre_at is not None else " ".join(visible.split())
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
        if self._main_at is not None:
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


def readable_text(html: str, base_url: str) -> ReadablePage:
    """``html`` as headings, paragraphs, list items, table rows and links."""
    reader = _Reader(base_url)
    reader.feed(html)
    reader.close()
    return reader.page()
