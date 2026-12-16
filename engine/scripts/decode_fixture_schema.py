"""Read the JSON response shapes used by the decode-fixture synthesiser."""

import json
import re
from collections.abc import Iterable

from decode_fixture_table import ROUTES, EnumSlot, Route
from upgrade_json import Json, JsonObject


class FixtureShapeError(ValueError):
    """A fixture body does not have the shape a synthesised value needs."""


def as_fixture_object(value: Json, fixture: str, path: str) -> JsonObject:
    """The value as a JSON object, or an error naming the fixture and path."""
    if isinstance(value, dict):
        return value
    raise FixtureShapeError(f"{fixture}: {path} is not an object: {json.dumps(value)[:200]}")


def _minimal(schema: Json, components: JsonObject, name: str) -> Json:
    """One minimal value a schema allows: required fields only."""
    if not isinstance(schema, dict):
        return None
    ref = schema.get("$ref")
    if isinstance(ref, str):
        return _minimal(components[ref.rsplit("/", 1)[-1]], components, name)
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return enum[0]
    const = schema.get("const")
    if isinstance(const, str):
        return const
    any_of = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(any_of, list) and any_of:
        for option in any_of:
            if isinstance(option, dict) and option.get("type") != "null":
                return _minimal(option, components, name)
        return None
    kind = schema.get("type")
    if kind == "array":
        return [_minimal(schema.get("items", {}), components, name)]
    if kind == "object" or "properties" in schema:
        properties = schema.get("properties")
        required = schema.get("required")
        row: JsonObject = {}
        if isinstance(properties, dict) and isinstance(required, list):
            for prop in required:
                if isinstance(prop, str) and prop in properties:
                    row[prop] = _minimal(properties[prop], components, prop)
        return row
    if kind == "integer" or kind == "number":
        return 0
    if kind == "boolean":
        return False
    # The app parses timestamp fields while decoding, format or not.
    if schema.get("format") == "date-time" or name == "time" or name.endswith("_at"):
        return "2026-01-01T00:00:00+00:00"
    return "fixture"


def _response_schemas(openapi: JsonObject, fixture: str) -> tuple[JsonObject, list[Json]]:
    paths = as_fixture_object(openapi.get("paths"), fixture, "openapi paths")
    components = as_fixture_object(openapi.get("components"), fixture, "openapi components")
    schemas = as_fixture_object(components.get("schemas"), fixture, "openapi schemas")
    route = next(item for item in ROUTES if item.name == fixture)
    where = f"openapi {route.method} {route.template}"
    operations = as_fixture_object(paths.get(route.template, {}), fixture, where)
    method = route.method.lower()
    if method not in operations:
        return schemas, []
    operation = as_fixture_object(operations[method], fixture, where)
    responses = as_fixture_object(operation.get("responses"), fixture, f"{where} responses")
    shapes: list[Json] = []
    for code in sorted(responses):
        if not code.startswith("2"):
            continue
        response = as_fixture_object(responses[code], fixture, f"{where} {code}")
        content = response.get("content")
        media = content.get("application/json") if isinstance(content, dict) else None
        if isinstance(media, dict) and "schema" in media:
            shapes.append(media["schema"])
    return schemas, shapes


def schema_row(openapi: JsonObject, fixture: str) -> Json:
    """A minimal row for a fixture whose live body has none."""
    components, responses = _response_schemas(openapi, fixture)
    if responses:
        return _minimal(responses[0], components, "")
    raise FixtureShapeError(f"{fixture}: no JSON response schema to synthesise from")


def _declares(schema: Json, components: JsonObject, parts: tuple[str, ...]) -> bool:
    if not isinstance(schema, dict):
        return False
    if not parts:
        return True
    ref = schema.get("$ref")
    if isinstance(ref, str):
        return _declares(components[ref.rsplit("/", 1)[-1]], components, parts)
    for key in ("anyOf", "oneOf", "allOf"):
        options = schema.get(key)
        if isinstance(options, list) and any(
            _declares(option, components, parts) for option in options
        ):
            return True
    field, rest = parts[0], parts[1:]
    if field == "[]":
        return _declares(schema.get("items"), components, rest)
    props = schema.get("properties")
    return isinstance(props, dict) and _declares(props.get(field), components, rest)


def declares_slot(openapi: JsonObject, slot: EnumSlot) -> bool:
    """Whether a JSON success response can contain this path, independent of its values."""
    components, responses = _response_schemas(openapi, slot.fixture)
    parts = tuple(re.findall(r"\[\]|[^.\[\]]+", slot.field))
    return any(_declares(response, components, parts) for response in responses)


def omitted_baseline_gets(openapi: JsonObject, routes: Iterable[Route]) -> dict[str, str]:
    """GET fixtures that this engine's own schema does not advertise."""
    paths = as_fixture_object(openapi.get("paths"), "baseline", "openapi paths")
    omitted: dict[str, str] = {}
    for route in routes:
        if route.method != "GET":
            continue
        operations = as_fixture_object(paths.get(route.template, {}), route.name, route.template)
        if "get" not in operations:
            omitted[route.name] = route.template
    return omitted


def item_rows(openapi: JsonObject) -> dict[str, JsonObject]:
    """One row per message item type, every declared key filled (task 883).

    A required-only row would leave out an optional key that one type
    reuses with another JSON shape, which is the break these rows exist
    to catch: the app decodes every item type into one struct.
    """
    components = as_fixture_object(openapi.get("components"), "messages", "openapi components")
    schemas = as_fixture_object(components.get("schemas"), "messages", "openapi schemas")
    message = as_fixture_object(schemas.get("MessageOut"), "messages", "MessageOut")
    props = as_fixture_object(message.get("properties"), "messages", "MessageOut properties")
    items = as_fixture_object(props.get("items"), "messages", "MessageOut.items")
    options = items.get("anyOf")
    arrays = [o for o in options if isinstance(o, dict)] if isinstance(options, list) else [items]
    union = next((o.get("items") for o in arrays if o.get("type") == "array"), None)
    refs = as_fixture_object(union, "messages", "MessageOut.items[]").get("oneOf")
    rows: dict[str, JsonObject] = {}
    for ref in refs if isinstance(refs, list) else []:
        name = str(as_fixture_object(ref, "messages", "item ref").get("$ref")).rsplit("/", 1)[-1]
        variant = as_fixture_object(schemas.get(name), "messages", name)
        fields = as_fixture_object(variant.get("properties"), "messages", f"{name} properties")
        row = {key: _minimal(schema, schemas, key) for key, schema in fields.items()}
        rows[str(row.get("type"))] = row
    return rows
