"""One JSON shape per key across every message item type (task 883).

Found in dot's audit of #1016 (task 866): ``message_draft`` sent ``to``
as a string while ``mail_draft`` sends it as a list. MaxKit decodes the
items of a message into one struct whose ``to`` is ``[String]?`` for any
type, and a message's items decode with a throwing decode, so one stored
draft failed the whole history on every shipped app. The schema gate saw
only an added type, never a key reused with another JSON type.

The check reads the item union of HEAD's schema and of the newest stable
tag's schema together: a key keeps one shape across all of them.
"""

import json
from pathlib import Path

from maxd.json_types import JsonObject, JsonValue
from support import api_compat_baseline as _b

_HEAD = Path(__file__).parents[2] / "openapi.json"


def _obj(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected a JSON object, got {value!r}"
    return value


def _shape(schema: JsonValue) -> str:
    """The JSON shape a decoder sees: type, item shape, referenced model."""
    node = _obj(schema)
    ref = node.get("$ref")
    if isinstance(ref, str):
        return ref.rsplit("/", 1)[-1]
    options = node.get("anyOf") or node.get("oneOf")
    if isinstance(options, list):
        shapes = {_shape(option) for option in options if _obj(option).get("type") != "null"}
        return "|".join(sorted(shapes))
    kind = node.get("type")
    if kind == "array":
        return f"array<{_shape(node.get('items', {}))}>"
    return str(kind)


def _union_refs(schemas: JsonObject) -> list[JsonValue]:
    """The ``oneOf`` list of ``MessageOut.items``, a nullable array."""
    items = _obj(_obj(_obj(schemas["MessageOut"])["properties"])["items"])
    options = items.get("anyOf")
    assert isinstance(options, list)
    array = next(_obj(option) for option in options if _obj(option).get("type") == "array")
    refs = _obj(array["items"]).get("oneOf")
    assert isinstance(refs, list)
    return refs


def item_variants(openapi: JsonObject) -> dict[str, JsonObject]:
    """The message item union's variants by name."""
    schemas = _obj(_obj(openapi["components"])["schemas"])
    names = [str(_obj(ref)["$ref"]).rsplit("/", 1)[-1] for ref in _union_refs(schemas)]
    return {name: _obj(schemas[name]) for name in names}


def key_conflicts(openapis: list[tuple[str, JsonObject]]) -> list[str]:
    """Every key that two item variants send with different shapes."""
    seen: dict[str, tuple[str, str]] = {}
    conflicts: list[str] = []
    for source, openapi in openapis:
        for name, variant in item_variants(openapi).items():
            for key, prop in _obj(variant.get("properties", {})).items():
                shape = _shape(prop)
                where = f"{source} {name}"
                first = seen.setdefault(key, (shape, where))
                if first[0] != shape:
                    conflicts.append(f"{key}: {first[1]} sends {first[0]}, {where} sends {shape}")
    return conflicts


def test_item_keys_keep_one_shape_across_head_and_the_baseline() -> None:
    tag = _b.newest_stable_tag()
    baseline, _api = _b.baseline(tag)
    head = _obj(json.loads(_HEAD.read_text()))

    assert key_conflicts([(tag, baseline), ("HEAD", head)]) == []


def test_a_reused_key_with_another_shape_is_caught() -> None:
    """The check itself: ``to`` planted as a string on a new item type."""
    head = _obj(json.loads(_HEAD.read_text()))
    schemas = _obj(_obj(head["components"])["schemas"])
    schemas["PlantedItem"] = {"properties": {"to": {"type": "string"}}}
    assert "MailDraftItem" in item_variants(head)
    _union_refs(schemas).append({"$ref": "#/components/schemas/PlantedItem"})

    assert key_conflicts([("HEAD", head)]) == [
        "to: HEAD MailDraftItem sends array<string>, HEAD PlantedItem sends string"
    ]
