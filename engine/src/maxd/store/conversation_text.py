"""Plain-language text for the conversation list."""

from unicodedata import normalize


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    if not text[limit - 1].isspace():
        prefix, separator, _ = head.rpartition(" ")
        if separator:
            head = prefix
    return head.rstrip() + "…"


def display_title(title: str | None, first_user_text: str | None) -> str | None:
    """Use the stored name or the first user message's first line.

    A chat with neither has no display title; the apps show their own localized placeholder.
    """
    if title is not None:
        return title
    lines = (first_user_text or "").splitlines()
    first_line = " ".join(lines[0].split()) if lines else ""
    return _shorten(first_line, 60) or None


def short_line(text: str, limit: int) -> str:
    """Collapse whitespace and shorten on a word boundary when possible."""
    return _shorten(" ".join(text.split()), limit)


def message_preview(text: str | None) -> str | None:
    """Flatten the last message to one line, or keep the absence of one."""
    return None if text is None else short_line(text, 120)


_TURKISH_I = str.maketrans({"I": "ı", "İ": "i"})


def search_keys(text: str) -> tuple[str, str]:
    """Fold Unicode with both the default and Turkish mappings for I."""
    normalized = normalize("NFC", " ".join(text.split()))
    return normalized.casefold(), normalized.translate(_TURKISH_I).casefold()


def search_matches(text: str, query: str, turkish_query: str) -> bool:
    """Match literal text, without treating any character as a wildcard."""
    folded, turkish = search_keys(text)
    return query in folded or turkish_query in turkish
