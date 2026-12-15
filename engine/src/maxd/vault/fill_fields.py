"""Which blob value fills which field, by autocomplete role (task 376).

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
    value = fields.get(key)
    return value if isinstance(value, str) and value else None


__all__ = ["field_role_for", "value_for_role"]
