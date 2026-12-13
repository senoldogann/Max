"""What a fetched body is, and its text. Pure functions, no request.

The declared media type decides most of the time; a type that says nothing
useful (``application/octet-stream``) is read from the first bytes instead,
so a PDF served by a file host still opens as a PDF.
"""

import codecs
import re
from typing import Literal

type DocumentKind = Literal["html", "pdf", "text", "binary"]

_HTML_TYPES: frozenset[str] = frozenset({"text/html", "application/xhtml+xml"})
_TEXT_TYPES: frozenset[str] = frozenset(
    {
        "application/json",
        "application/xml",
        "application/javascript",
        "application/x-javascript",
        "application/yaml",
        "application/x-yaml",
        "application/toml",
        "application/sql",
        "application/csv",
        "application/x-sh",
    }
)
_SNIFF_BYTES = 4096
_META_CHARSET: re.Pattern[bytes] = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.IGNORECASE
)
_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def _looks_like_text(head: bytes) -> bool:
    """Whether the first bytes decode as UTF-8 and carry no NUL."""
    sample = head[:_SNIFF_BYTES]
    if b"\x00" in sample:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")(errors="strict").decode(sample, final=False)
    except UnicodeDecodeError:
        return False
    return True


def document_kind(media_type: str, head: bytes) -> DocumentKind:
    """How to read a body: by its declared type, or by its first bytes."""
    media_type = media_type.partition(";")[0].strip().lower()
    if media_type in _HTML_TYPES:
        return "html"
    if media_type == "application/pdf":
        return "pdf"
    if (
        media_type.startswith("text/")
        or media_type.endswith(("+json", "+xml"))
        or media_type in _TEXT_TYPES
    ):
        return "text"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        return "html"
    return "text" if _looks_like_text(head) else "binary"


def _bom_charset(body: bytes) -> str | None:
    return next((label for mark, label in _BOMS if body.startswith(mark)), None)


def _meta_charset(body: bytes) -> str | None:
    found: re.Match[bytes] | None = _META_CHARSET.search(body[:_SNIFF_BYTES])
    return found.group(1).decode("ascii", errors="replace") if found is not None else None


def decode_body(body: bytes, header_charset: str | None) -> str:
    """The body as text: the header's charset, a byte-order mark or a ``<meta>`` tag, else UTF-8.

    A body in a charset that is not known is read as UTF-8 with replacement
    characters rather than refused: the words still reach the model, and a
    page that labels its charset wrongly is the page's own fault.
    """
    label = header_charset or _bom_charset(body) or _meta_charset(body) or "utf-8"
    try:
        return body.decode(label, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")
