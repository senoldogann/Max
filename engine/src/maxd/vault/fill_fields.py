"""Which blob value fills which field, by autocomplete role (tasks 376, 311).

A token of another kind, or one the blob cannot answer honestly
(``given-name`` for a single stored ``name``), has no role: the fill
refuses as the wrong field before any secret is read.
"""

import json
from typing import cast

_ROLES: dict[str, dict[str, str]] = {
    "address": {
        "street-address": "lines",
        "address-line1": "line1",
        "address-line2": "line2",
        "address-level2": "city",
        "postal-code": "postal_code",
        "country": "country",
        "country-name": "country",
    },
    "personal_info": {"name": "name", "email": "email", "tel": "phone", "bday": "date_of_birth"},
    # Card (task 311): cc-type has no role — brand is metadata the card
    # shows, not a blob value — and cc-given-name/cc-family-name cannot be
    # answered honestly from the one stored cardholder name.
    "card": {
        "cc-number": "number",
        "cc-exp": "expiry",
        "cc-exp-month": "expiry_month",
        "cc-exp-year": "expiry_year",
        "cc-csc": "cvc",
        "cc-name": "name",
    },
}


def field_role_for(kind: str, autocomplete: str) -> str | None:
    """The role for ``kind`` on a field, or ``None``: any token counts
    (``shipping postal-code``), the first of this kind wins."""
    roles = _ROLES.get(kind, {})
    for token in autocomplete.lower().split():
        if token in roles:
            return token
    return None


def value_for_role(kind: str, blob: str, role: str) -> str | None:
    """The one blob value for ``role``, or ``None`` when the entry lacks it."""
    key = _ROLES.get(kind, {}).get(role)
    if key is None:
        return None
    try:
        parsed: object = json.loads(blob)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    fields = cast(dict[str, object], parsed)
    if key in ("lines", "line1", "line2"):
        lines = fields.get("lines")
        if not isinstance(lines, list) or not all(
            isinstance(line, str) for line in cast(list[object], lines)
        ):
            return None
        texts = cast(list[str], lines)
        if key == "lines":
            joined = "\n".join(text for text in texts if text)
            return joined or None
        index = 0 if key == "line1" else 1
        return texts[index] if index < len(texts) and texts[index] else None
    if kind == "card":
        return _card_value(fields, key)
    value = fields.get(key)
    return value if isinstance(value, str) and value else None


def _card_value(fields: dict[str, object], key: str) -> str | None:
    """The card value for ``key``, or ``None`` when the blob is malformed.

    A damaged card fills nothing: the number must be 12-19 digits (spaces
    and dashes allowed as stored), the expiry a real MM/YY month, the CVC
    3-4 digits. The split expiry fields derive from the one stored MM/YY,
    the year as YYYY, so the three expiry roles can never disagree.
    """
    if key in ("expiry", "expiry_month", "expiry_year"):
        expiry = fields.get("expiry")
        if not isinstance(expiry, str):
            return None
        month, sep, year = expiry.partition("/")
        if (
            sep != "/"
            or len(month) != 2
            or len(year) != 2
            or not month.isascii()
            or not month.isdigit()
            or not year.isascii()
            or not year.isdigit()
            or not 1 <= int(month) <= 12
        ):
            return None
        return {"expiry": expiry, "expiry_month": month, "expiry_year": f"20{year}"}[key]
    value = fields.get(key)
    if not isinstance(value, str) or not value:
        return None
    if key == "number":
        digits = value.replace(" ", "").replace("-", "")
        if not digits.isascii() or not digits.isdigit() or not 12 <= len(digits) <= 19:
            return None
    if key == "cvc" and (not value.isascii() or not value.isdigit() or len(value) not in (3, 4)):
        return None
    return value


__all__ = ["field_role_for", "value_for_role"]
