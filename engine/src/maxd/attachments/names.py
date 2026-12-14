"""An attachment's original name: what the client sent, made safe to keep.

The client sends the name in ``X-Max-Filename`` as RFC 8187 / percent-encoded
UTF-8, because an HTTP header cannot carry arbitrary text. The engine decodes
it, drops control, format (including every bidirectional override) and
separator characters, caps its length, and stores the result. Nothing ever
builds a path from a name: files are stored as ``attachments/<id>``.
"""

import unicodedata
from urllib.parse import quote, unquote

from maxd.attachments.limits import MAX_NAME_CHARS

#: Categories dropped from a name: control, format (bidi overrides, zero-width),
#: surrogate and line/paragraph separators.
_DROPPED = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})


class InvalidName(ValueError):
    """The header holds no usable name."""


def decode_header_name(raw: str | None) -> str:
    """The name ``X-Max-Filename`` carries, decoded and sanitised.

    Raises :class:`InvalidName` when the header is missing, is not valid
    percent-encoded UTF-8, or holds nothing a person could read.
    """
    if raw is None:
        raise InvalidName("X-Max-Filename is required.")
    try:
        decoded = unquote(raw, errors="strict")
    except UnicodeDecodeError:
        raise InvalidName("X-Max-Filename is not percent-encoded UTF-8.") from None
    return sanitize_name(decoded)


def sanitize_name(value: str) -> str:
    """``value`` without control, bidi or separator characters, length-capped.

    Raises :class:`InvalidName` when nothing readable is left.
    """
    kept = "".join(char for char in value if unicodedata.category(char) not in _DROPPED)
    # A separator would make the stored name look like a path.
    kept = kept.replace("/", "-").replace("\\", "-")
    kept = " ".join(kept.split())
    if not kept:
        raise InvalidName("The file name is empty.")
    return kept[:MAX_NAME_CHARS]


def encode_header_name(name: str) -> str:
    """``name`` in the RFC 8187 / percent-encoded form a header carries."""
    return quote(name, safe="")
