"""Typed JSON values for the upgrade test (task 364).

Standard library only. The engine's replies are parsed into ``Json`` once,
then narrowed field by field; a reply of the wrong shape raises
``JsonShapeError`` naming the field and the value it got.
"""

import json

type Json = bool | int | float | str | list[Json] | dict[str, Json] | None
type JsonObject = dict[str, Json]


class JsonShapeError(ValueError):
    """An engine reply or manifest did not have the shape the test expects."""


def _masked(value: Json) -> Json:
    """The value with every ``token`` field hidden, at any depth.

    A pairing exchange reply carries the new device's token; a shape
    error about that reply must never print it (task 364 review).
    """
    if isinstance(value, dict):
        return {
            key: "<redacted>" if key == "token" else _masked(item) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_masked(item) for item in value]
    return value


def _preview(value: Json) -> str:
    return json.dumps(_masked(value), ensure_ascii=False)[:300]


def parse(raw: str) -> Json:
    """Parse JSON text; an empty body is an empty object, as the API returns for 204."""
    if not raw:
        return {}
    parsed: Json = json.loads(raw)
    return parsed


def as_object(value: Json) -> JsonObject:
    if isinstance(value, dict):
        return value
    raise JsonShapeError(f"expected a JSON object, got {_preview(value)}")


def as_list(value: Json) -> list[Json]:
    if isinstance(value, list):
        return value
    raise JsonShapeError(f"expected a JSON array, got {_preview(value)}")


def objects(value: Json) -> list[JsonObject]:
    return [as_object(item) for item in as_list(value)]


def field(item: JsonObject, key: str) -> Json:
    if key in item:
        return item[key]
    raise JsonShapeError(f"missing {key!r} in {_preview(item)}")


def text(item: JsonObject, key: str) -> str:
    value = field(item, key)
    if isinstance(value, str):
        return value
    raise JsonShapeError(f"{key!r} is not a string in {_preview(item)}")


def integer(item: JsonObject, key: str) -> int:
    value = field(item, key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise JsonShapeError(f"{key!r} is not an integer in {_preview(item)}")


def flag(item: JsonObject, key: str) -> bool:
    value = field(item, key)
    if isinstance(value, bool):
        return value
    raise JsonShapeError(f"{key!r} is not a boolean in {_preview(item)}")


def optional_text(item: JsonObject, key: str) -> str | None:
    """A string field the API leaves out or sets to null when it does not apply."""
    value = item.get(key)
    if value is None or isinstance(value, str):
        return value
    raise JsonShapeError(f"{key!r} is not a string or null in {_preview(item)}")


def optional_object(item: JsonObject, key: str) -> JsonObject | None:
    """An object field the API leaves out or sets to null when it does not apply."""
    value = item.get(key)
    return None if value is None else as_object(value)


def text_map(value: Json) -> dict[str, str]:
    item = as_object(value)
    return {key: text(item, key) for key in item}


def text_list(value: Json) -> list[str]:
    items = as_list(value)
    if all(isinstance(entry, str) for entry in items):
        return [entry for entry in items if isinstance(entry, str)]
    raise JsonShapeError(f"expected an array of strings, got {_preview(value)}")


def flag_list(value: Json) -> list[bool]:
    items = as_list(value)
    if all(isinstance(entry, bool) for entry in items):
        return [entry for entry in items if isinstance(entry, bool)]
    raise JsonShapeError(f"expected an array of booleans, got {_preview(value)}")
