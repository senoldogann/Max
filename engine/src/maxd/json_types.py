"""Shared JSON value types.

Every JSON-shaped value in the engine uses these aliases instead of
``Any``; readers narrow them with ``isinstance`` or ``match``.
"""

JsonValue = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
"""One JSON value: a scalar, an array of values, or an object of values."""

JsonObject = dict[str, JsonValue]
"""One JSON object."""
