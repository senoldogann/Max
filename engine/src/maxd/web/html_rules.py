"""The HTML tag tables the page reader (``maxd.web.text``) decides by.

Kept apart from the reader so each file stays small. The rule for every
table: when unsure, do not close a hidden element. Over-hiding is the safe
direction; a leak is not. Where the HTML tree builder's rule is more than a
line or two (quirks mode, foster parenting, the adoption agency), the
variant chosen here keeps the region hidden.
"""

import re

_HIDDEN_STYLE: re.Pattern[str] = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)", re.IGNORECASE
)


def is_hidden(attributes: dict[str, str]) -> bool:
    """Whether the markup itself hides the element."""
    return (
        "hidden" in attributes
        or attributes.get("aria-hidden", "").lower() == "true"
        or _HIDDEN_STYLE.search(attributes.get("style", "")) is not None
    )


def is_furniture(tag: str, attributes: dict[str, str]) -> bool:
    """Whether the element is page furniture or hidden, so its text is dropped."""
    role = attributes.get("role", "").lower().partition(" ")[0]
    return tag in SKIPPED_TAGS or is_hidden(attributes) or role in SKIPPED_ROLES


SKIPPED_TAGS: frozenset[str] = (
    frozenset({"script", "style", "noscript", "template", "svg", "canvas", "iframe"})
    | frozenset({"object", "embed", "select", "option", "textarea", "button", "dialog"})
    | frozenset({"nav", "footer", "aside", "audio", "video", "map", "head", "noembed", "noframes"})
)
SKIPPED_ROLES: frozenset[str] = frozenset(
    {"navigation", "contentinfo", "complementary", "search", "dialog", "alertdialog", "menu"}
)
BLOCK_TAGS: frozenset[str] = (
    frozenset({"p", "div", "section", "article", "main", "header", "blockquote", "figure"})
    | frozenset({"figcaption", "address", "details", "summary", "fieldset", "dl", "dt", "dd"})
    | frozenset({"table", "thead", "tbody", "tfoot", "caption", "form", "ul", "ol", "pre", "hr"})
)
HEADING_TAGS: frozenset[str] = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
CELL_TAGS: frozenset[str] = frozenset({"td", "th"})
MAIN_TAGS: frozenset[str] = frozenset({"main", "article"})
# Void elements never open, so they can neither start nor end a skipped region.
VOID_TAGS: frozenset[str] = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input"}
) | frozenset({"link", "meta", "param", "source", "track", "wbr", "frame", "keygen", "image"})
# Integration points: foreign elements whose children are HTML. An
# ``annotation-xml`` joins them only with an HTML encoding, but it is a
# scope boundary either way, so it is listed with them here.
SVG_INTEGRATION_TAGS: frozenset[str] = frozenset({"foreignobject", "desc", "title"})
MATH_INTEGRATION_TAGS: frozenset[str] = frozenset({"mi", "mo", "mn", "ms", "mtext"})
INTEGRATION_TAGS: frozenset[str] = (
    SVG_INTEGRATION_TAGS | MATH_INTEGRATION_TAGS | frozenset({"annotation-xml"})
)
# The HTML elements that end an HTML scope (the tree builder's "has an
# element in scope" list, plus ``select``): ``</div>`` inside a table cell
# or a ``select`` cannot close a div outside it. Foreign integration
# points and ``annotation-xml`` are boundaries too, filed by namespace in
# the stack, so their names are not repeated here.
SCOPE_BOUNDARIES: frozenset[str] = frozenset(
    {
        "applet",
        "caption",
        "html",
        "marquee",
        "object",
        "table",
        "td",
        "template",
        "th",
        "select",
    }
)
# Table-part end tags use table scope, so ``</td>`` cannot pop through an
# inner table, while ``</table>`` still pops through an unclosed cell.
TABLE_SCOPE_BOUNDARIES: frozenset[str] = frozenset({"html", "table", "template"})
TABLE_PART_TAGS: frozenset[str] = frozenset(
    {"caption", "colgroup", "thead", "tbody", "tfoot", "tr", "td", "th"}
)
# Start tags that close an open ``p`` (in button scope). Table and the table
# sections are absent on purpose: a ``table`` closes a ``p`` only outside
# quirks mode, which the page chooses, and a section or caption start tag in
# body content is ignored, so neither may end a hidden ``p``.
P_CLOSERS: frozenset[str] = (
    frozenset({"address", "article", "aside", "blockquote", "details", "dialog", "div", "dl"})
    | frozenset({"fieldset", "figcaption", "figure", "footer", "form", "header", "hgroup", "hr"})
    | frozenset({"center", "dir", "listing"})
    | frozenset({"main", "menu", "nav", "ol", "p", "pre", "section", "summary", "ul", "xmp"})
    | HEADING_TAGS
    | frozenset({"li", "dt", "dd"})
)
# The tree builder's "special" category (the common members): the search for
# an open ``li``/``dt``/``dd`` stops at a special element other than address,
# div and p, and a generic end tag is ignored when a special element is open
# inside the element it names.
SPECIAL_TAGS: frozenset[str] = (
    frozenset({"address", "applet", "article", "aside", "blockquote", "body", "button", "caption"})
    | frozenset({"colgroup", "dd", "details", "div", "dl", "dt", "fieldset"})
    | frozenset({"figure", "footer", "form", "frame", "frameset", "head", "header"})
    | frozenset({"html", "iframe", "li", "listing", "marquee", "menu", "nav"})
    | frozenset({"noembed", "noframes", "noscript", "object", "ol", "p", "plaintext", "pre"})
    | frozenset({"script", "section", "select", "style", "table", "tbody"})
    | frozenset({"td", "textarea", "tfoot", "th", "thead", "title", "tr", "ul"})
    | frozenset({"xmp", "center", "dir", "figcaption", "hgroup", "main", "summary", "template"})
    | HEADING_TAGS
)
# Implied end tags (HTML spec, optional tags): a start tag closes the open
# elements listed for it, so a hidden ``li`` ends at the next ``li`` and a
# hidden ``p`` at the next block; the search stops at its container or scope.
# Headings and option/optgroup are handled in the reader: they close only a
# heading/option that is the current node, nothing deeper.
IMPLIED_END: dict[str, frozenset[str]] = {tag: frozenset({"p"}) for tag in P_CLOSERS}
IMPLIED_END.update(
    {
        "li": frozenset({"li", "p"}),
        "dt": frozenset({"dt", "dd", "p"}),
        "dd": frozenset({"dt", "dd", "p"}),
        "td": frozenset({"td", "th"}),
        "th": frozenset({"td", "th"}),
        "tr": frozenset({"tr", "td", "th"}),
        "caption": frozenset({"caption", "colgroup"}),
        "colgroup": frozenset({"caption", "colgroup"}),
    }
)
for _section in ("thead", "tbody", "tfoot"):
    IMPLIED_END[_section] = frozenset({"thead", "tbody", "tfoot", "tr", "td", "th"})
_LI_STOP: frozenset[str] = (
    (SPECIAL_TAGS - frozenset({"address", "div", "p", "li"}))
    | SCOPE_BOUNDARIES
    | INTEGRATION_TAGS
    | frozenset({"svg", "math"})
)
_DT_STOP: frozenset[str] = (
    (SPECIAL_TAGS - frozenset({"address", "div", "p", "dt", "dd"}))
    | SCOPE_BOUNDARIES
    | INTEGRATION_TAGS
    | frozenset({"svg", "math"})
)
IMPLIED_STOP: dict[str, frozenset[str]] = {
    "li": _LI_STOP,
    **dict.fromkeys(("dt", "dd"), _DT_STOP),
}
# End tags with their own tree-builder rule. Every other end tag is generic:
# it is ignored when a special element is open inside the element it names,
# so ``</span>`` cannot pop through a ``div``. Formatting elements (``a``
# and friends) are generic here on purpose: the adoption agency would move
# nodes around, and ignoring the end tag over-hides instead of leaking.
SPECIFIC_END_TAGS: frozenset[str] = (
    frozenset({"address", "article", "aside", "blockquote", "button", "details", "dialog", "div"})
    | frozenset({"dl", "fieldset", "figcaption", "figure", "footer", "form", "header", "hgroup"})
    | frozenset({"main", "menu", "nav", "ol", "pre", "section", "summary", "ul", "center", "dir"})
    | frozenset({"p", "li", "dt", "dd", "applet", "marquee", "object", "select", "option"})
    | frozenset({"optgroup", "head", "body", "html", "template", "svg", "math", "title"})
    | frozenset(
        {"textarea", "script", "style", "noscript", "iframe", "frameset", "listing", "table"}
    )
    | TABLE_PART_TAGS
    | HEADING_TAGS
)
# The foreign elements in the tree builder's "special" category, filed by
# namespace: an SVG ``title`` is special, an HTML ``desc`` is not, and a
# MathML ``thead`` is an ordinary foreign element.
SVG_SPECIAL_TAGS: frozenset[str] = frozenset({"foreignobject", "desc", "title"})
MATH_SPECIAL_TAGS: frozenset[str] = frozenset({"mi", "mo", "mn", "ms", "mtext", "annotation-xml"})
# Active-formatting markers: formatting elements opened inside one of
# these are not reconstructed outside it, so a hidden one popped with its
# marker stops hiding there.
MARKER_TAGS: frozenset[str] = frozenset(
    {"td", "th", "caption", "button", "object", "marquee", "applet", "template"}
)
# Formatting elements are reconstructed around later text when a block end
# tag pops them, so a hidden one popped by anything but its own end tag
# hides later text, through its clone, until its own end tag or a marker.
FORMATTING_TAGS: frozenset[str] = frozenset(
    {
        "a",
        "b",
        "big",
        "code",
        "em",
        "font",
        "i",
        "nobr",
        "s",
        "small",
        "strike",
        "strong",
        "tt",
        "u",
    }
)
# Start tags that may appear in the head; anything else ends the head, as a
# browser does when the body content starts without a ``</head>``.
HEAD_TAGS: frozenset[str] = frozenset(
    {"html", "head", "title", "meta", "link", "base", "style", "script", "noscript", "template"}
) | frozenset({"noframes", "basefont", "bgsound"})
FLUSH_START_TAGS: frozenset[str] = BLOCK_TAGS | HEADING_TAGS | frozenset({"br", "li", "tr"})
FLUSH_END_TAGS: frozenset[str] = (
    BLOCK_TAGS | HEADING_TAGS | frozenset({"dialog", "li", "pre", "tr"})
)
# The stack depth cap, as Blink's: past it, elements are counted, not
# stacked, so a hostile page of nested tags costs linear time. Text past
# the cap inside a hidden element stays hidden until the overflow closes.
MAX_DEPTH = 512

# Start tags that break out of foreign content (``svg``/``math``): a browser
# pops the foreign elements and inserts the element as HTML, unless it is
# inside an integration point (foreignObject, desc, an SVG title, or a
# MathML text integration point).
BREAKOUT_TAGS: frozenset[str] = (
    frozenset({"b", "big", "blockquote", "body", "br", "center", "code", "dd", "div", "dl"})
    | frozenset({"dt", "em", "embed", "head", "hr", "i", "img", "li", "listing", "menu"})
    | frozenset({"meta", "nobr", "ol", "p", "pre", "ruby", "s", "small", "span", "strong"})
    | frozenset({"strike", "sub", "sup", "table", "tt", "u", "ul", "var"})
    | HEADING_TAGS
)

# The boundary lists the stack keeps per scope kind: the general scope,
# table scope, and the stop sets of the li and dt/dd implied-end searches.
BOUNDARY_KINDS: tuple[str, ...] = ("scope", "table", "li", "dt")
# The table context a table-part start tag clears back to: a cell clears to
# its row (or section or table), a row to its section or table, the rest to
# the table itself.
ROW_CONTEXT: tuple[str, ...] = ("table", "tbody", "thead", "tfoot", "tr")
SECTION_CONTEXT: tuple[str, ...] = ("table", "tbody", "thead", "tfoot")
# The HTML elements whose innermost index the stack keeps by name, so a
# foreign ``tr``, ``button`` or ``select`` is never taken for the HTML one.
HTML_INDEXED: tuple[str, ...] = (
    *ROW_CONTEXT,
    "td",
    "th",
    "caption",
    "template",
    "button",
    "ol",
    "ul",
    "form",
    "select",
)

# Start tags allowed inside a select; formatting elements are allowed in
# current browsers, so a hidden one there is reconstructed after it.
SELECT_ALLOWED: frozenset[str] = (
    frozenset({"option", "optgroup", "script", "template", "hr", "select"}) | FORMATTING_TAGS
)
