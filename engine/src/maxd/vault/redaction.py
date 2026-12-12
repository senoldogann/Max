"""Pure redaction of filled secrets from model-bound strings (task 310).

A run that filled a vault entry keeps the value in memory for the rest
of the run — it does not "drop it" — so every string the model can read
after the fill (snapshot, read, find, errors, URL, title, approval text)
has the value stripped out of it. The forms cover how a value can show
up again: the value itself, its digits-only form, and, for a run of
digits, its spaced and dashed groupings. Nothing here touches the
browser or the store; the run's ledger owns the list (see
``RunActivity``) and the tool registry applies it to every result.
"""

import json
import re
from collections.abc import Iterable
from urllib.parse import quote, quote_plus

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


def _encoded_forms(value: str) -> set[str]:
    """How ``value`` shows up encoded: URL-encoded and JSON-escaped.

    A GET form submit puts the value in the URL as ``quote_plus``; the
    snapshot escapes ``"`` and ``\\`` the way JSON does, with
    ``ensure_ascii`` on and off. Percent-hex digits may be upper- or
    lowercase, so these forms match case-insensitively (see
    :func:`redact_text`).
    """
    forms = {quote(value, safe=""), quote_plus(value)}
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


def redact_text(text: str, secrets: Iterable[str]) -> str:
    """``text`` with every secret (and its forms) replaced by ``REDACTED``.

    Longest form first, so a spaced form is not half-masked by its own
    digits. The encoded forms match case-insensitively — percent-hex
    digits read either way — while the value and its digit forms match
    exactly. A text with no secrets comes back unchanged.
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
    return redacted


__all__ = ["REDACTED", "redact_text", "secret_forms"]
