"""Pure redaction of filled secrets from model-bound strings (task 310).

A run that filled a vault entry keeps the value in memory for the rest
of the run — it does not "drop it" — so every string the model can read
after the fill (snapshot, read, find, errors, URL, title, approval text)
has the value stripped out of it. The forms cover how a value can show
up again: the value itself, its digits-only form, and, for a run of
digits, its spaced and dashed groupings. Nothing here touches the
browser or the store; the run's ledger owns the list (see
``RunActivity``) and the tool registry applies it to every result.

A GET form submit puts the value in the URL in the browser's
application/x-www-form-urlencoded serialisation, which differs from
Python's ``quote_plus`` (Chrome encodes ``~`` as ``%7E`` and leaves
``*``; ``quote_plus`` does the reverse), so the WHATWG form is a
form of its own, and a URL-encoded token is also redacted after
``unquote_plus`` when the decoded token holds the value. A value a
page encoded in a non-UTF-8 charset (Latin-1 ``%E4`` for ``ä``) is
not covered: the bytes do not decode to the value under UTF-8.
"""

import json
import re
from collections.abc import Iterable
from urllib.parse import quote, quote_plus, unquote_plus

#: What a redacted secret reads as in a model-bound string.
REDACTED = "[redacted]"

#: Derived forms shorter than this are never redacted: replacing a one-
#: or two-character string would mangle ordinary text. The full value
#: itself is always redacted, however short it is.
_MIN_FORM_LENGTH = 4

#: A digits-only form counts as card-like when the digits are at least
#: eight and make up most of the value: a card number, not a password
#: that happens to hold digits ("2024" is not redacted everywhere).
_CARD_MIN_DIGITS = 8


def _card_like(value: str) -> bool:
    """Whether ``value`` reads as a card number: mostly digits, at least eight."""
    digits = "".join(char for char in value if char.isdigit())
    return len(digits) >= _CARD_MIN_DIGITS and len(digits) * 2 >= len(value)


def _form_urlencoded(value: str) -> str:
    """``value`` as a browser serialises it for a form submit (WHATWG).

    Letters, digits and ``*-._`` stay, a space becomes ``+``, and
    every other byte of the UTF-8 form is ``%XX`` in upper case.
    This is the form a GET submit leaves in the URL; Python's
    ``quote_plus`` encodes ``*`` and leaves ``~``, the reverse.
    """
    kept = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789*-._")
    out: list[str] = []
    for char in value:
        if char in kept:
            out.append(char)
        elif char == " ":
            out.append("+")
        else:
            for byte in char.encode("utf-8"):
                out.append(f"%{byte:02X}")
    return "".join(out)


def _encoded_forms(value: str) -> set[str]:
    """How ``value`` shows up encoded: URL-encoded and JSON-escaped.

    A GET form submit puts the value in the URL as the browser's
    WHATWG form encoding (and Python's ``quote_plus`` for comparison);
    the snapshot escapes ``"`` and ``\\`` the way JSON does, with
    ``ensure_ascii`` on and off. Percent-hex digits may be upper- or
    lowercase, so these forms match case-insensitively (see
    :func:`redact_text`).
    """
    forms = {quote(value, safe=""), quote_plus(value), _form_urlencoded(value)}
    for ensure_ascii in (True, False):
        escaped = json.dumps(value, ensure_ascii=ensure_ascii)[1:-1]
        forms.add(escaped)
    return forms


def secret_forms(value: str) -> tuple[str, ...]:
    """The value and its alternate forms, longest first.

    The full value is always redacted, however short. A derived form
    is only worth matching when it is long enough itself: digits-only,
    spaced and dashed groupings only for card-like values (see
    :func:`_card_like`), and the URL-encoded and JSON-escaped forms
    only when they reach the minimum length.
    """
    forms = {value}
    if _card_like(value):
        digits = "".join(char for char in value if char.isdigit())
        forms.add(digits)
        forms.add(" ".join(digits[i : i + 4] for i in range(0, len(digits), 4)))
        forms.add("-".join(digits[i : i + 4] for i in range(0, len(digits), 4)))
    forms |= _encoded_forms(value)
    return tuple(
        form
        for form in sorted(forms, key=len, reverse=True)
        if form == value or len(form) >= _MIN_FORM_LENGTH
    )


#: A run of characters that can carry a URL-encoded value: letters,
#: digits and the characters a form encoding leaves or produces.
#: ``:``, ``/``, ``?``, ``=`` and ``&`` are not in it, so a query
#: string splits into its keys and values before matching.
_URL_TOKEN = re.compile(r"[A-Za-z0-9%+._~*!'()$-]+")


def _redact_url_tokens(text: str, secret: str) -> str:
    """``text`` with URL-encoded tokens that decode to ``secret`` redacted.

    A value can reach a URL in an encoding no fixed form predicts
    (``%20`` for a space where the form encoding writes ``+``), so a
    token that carries encoding evidence (``%`` or ``+``) is decoded
    with ``unquote_plus`` and redacted whole when the decoded token
    holds the value. Plain words carry no such evidence and are left
    alone.
    """

    def replace(match: "re.Match[str]") -> str:
        token = match.group(0)
        if "%" not in token and "+" not in token:
            return token
        if secret in unquote_plus(token):
            return REDACTED
        return token

    return _URL_TOKEN.sub(replace, text)


def redact_text(text: str, secrets: Iterable[str]) -> str:
    """``text`` with every secret (and its forms) replaced by ``REDACTED``.

    Longest form first, so a spaced form is not half-masked by its own
    digits. The encoded forms match case-insensitively — percent-hex
    digits read either way — while the value and its digit forms match
    exactly. A URL-encoded token is also redacted after ``unquote_plus``
    when the decoded token holds the value. A text with no secrets
    comes back unchanged.
    """
    redacted = text
    for secret in secrets:
        if not secret:
            continue
        encoded: set[str] = _encoded_forms(secret)
        for form in secret_forms(secret):
            if form in encoded:
                redacted = re.sub(
                    re.escape(form), lambda _: REDACTED, redacted, flags=re.IGNORECASE
                )
            else:
                redacted = redacted.replace(form, REDACTED)
        redacted = _redact_url_tokens(redacted, secret)
    return redacted


__all__ = ["REDACTED", "redact_text", "secret_forms"]
