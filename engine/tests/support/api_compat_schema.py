"""Typed JSON-schema walking helpers for the contract classifier."""

from maxd.json_types import JsonObject, JsonValue

_IGNORED_KEYS = {"title", "description", "examples"}
_REF_PREFIXES = ("#/components/schemas/", "#/$defs/")
#: Keys whose values are maps of field name to schema: every name is a
#: field, even one called ``title``, so only the values normalise.
_FIELD_MAPS = {"properties", "patternProperties", "$defs", "definitions"}


def obj(value: JsonValue) -> JsonObject:
    """The value as an object, or an empty object for anything else."""
    return value if isinstance(value, dict) else {}


def arr(value: JsonValue) -> list[JsonValue]:
    """The value as an array, or an empty array for anything else."""
    return value if isinstance(value, list) else []


def local_ref_name(ref: JsonValue) -> str | None:
    """The component name of a local ``$ref``, or None for anything else."""
    if not isinstance(ref, str):
        return None
    for prefix in _REF_PREFIXES:
        if ref.startswith(prefix):
            return ref.removeprefix(prefix)
    return None


def resolve(schema: JsonValue, components: JsonObject, seen: frozenset[str]) -> JsonValue:
    """Resolve a local ``$ref`` one level, keeping sibling keys."""
    if not isinstance(schema, dict):
        return schema
    name = local_ref_name(schema.get("$ref"))
    if name is None:
        return schema
    if name in seen:
        return {"type": "object", "x-recursive-ref": name}
    target = components.get(name)
    if not isinstance(target, dict):
        return schema
    merged = dict(target)
    merged.update({key: value for key, value in schema.items() if key != "$ref"})
    return merged


def deep_resolve(schema: JsonValue, components: JsonObject, seen: frozenset[str]) -> JsonValue:
    """Expand every local ``$ref`` so equality and recursion see fields,
    not names. A recursive reference becomes a nameless marker."""
    if isinstance(schema, dict):
        name = local_ref_name(schema.get("$ref"))
        if name is not None:
            if name in seen:
                return {"type": "object", "x-recursive": True}
            target = components.get(name)
            if isinstance(target, dict):
                merged = dict(target)
                merged.update({k: v for k, v in schema.items() if k != "$ref"})
                return deep_resolve(merged, components, seen | {name})
        return {
            key: deep_resolve(value, components, seen)
            for key, value in schema.items()
            if key not in ("$defs", "definitions")
        }
    if isinstance(schema, list):
        return [deep_resolve(item, components, seen) for item in schema]
    return schema


def normalise(schema: JsonValue) -> JsonValue:
    """Drop noise keys from schema dicts; sort the set-valued keys.

    ``title``/``description``/``examples`` are noise only as schema
    annotations: inside ``properties`` they are field names, and
    dropping them made ten schemas' ``title`` field invisible
    (task 365 review item 1), so a field map keeps every name and
    normalises only each field's schema.
    """
    if isinstance(schema, dict):
        out: JsonObject = {}
        for key, value in schema.items():
            if key in _IGNORED_KEYS:
                continue
            if key in _FIELD_MAPS and isinstance(value, dict):
                out[key] = {name: normalise(field) for name, field in value.items()}
            else:
                out[key] = normalise(value)
        for key in ("required", "enum", "anyOf"):
            value = out.get(key)
            if isinstance(value, list):
                out[key] = sorted(value, key=repr)
        return out
    if isinstance(schema, list):
        return [normalise(item) for item in schema]
    return schema


def schemas(schema: JsonObject) -> JsonObject:
    """The component schemas of an OpenAPI document."""
    return obj(obj(schema.get("components")).get("schemas"))


def request_media(operation: JsonObject) -> set[str]:
    """The media types an operation's request body declares."""
    return set(obj(obj(operation.get("requestBody")).get("content")))


def response_media(response: JsonValue) -> set[str]:
    """The media types a response declares."""
    return set(obj(obj(response).get("content")))


def body_schema(operation: JsonObject) -> JsonValue:
    """The JSON or plain-text request-body schema of an operation, or None."""
    content = obj(obj(operation.get("requestBody")).get("content"))
    for media in ("application/json", "text/plain"):
        schema = obj(content.get(media)).get("schema")
        if schema is not None:
            return schema
    return None


def response_schema(response: JsonValue) -> JsonValue:
    """The first response-body schema of a response, or None."""
    for media in obj(obj(response).get("content")).values():
        if isinstance(media, dict) and "schema" in media:
            return media["schema"]
    return None


def is_null(schema: JsonValue) -> bool:
    return isinstance(schema, dict) and schema.get("type") == "null"


def is_array_of(array_schema: JsonValue, scalar_schema: JsonValue) -> bool:
    if not isinstance(array_schema, dict) or array_schema.get("type") != "array":
        return False
    items = array_schema.get("items")
    return normalise(items if items else {}) == normalise(scalar_schema)


def member_key(schema: JsonValue, components: JsonObject) -> str:
    """A union member's identity: its ``type`` const, else its whole
    normalised text (truncating it let two inline members collide,
    review item 7). Members reach here deep-resolved, so no ``$ref``
    name is ever seen."""
    resolved = resolve(schema, components, frozenset())
    if isinstance(resolved, dict):
        const = obj(obj(resolved.get("properties")).get("type")).get("const")
        if const:
            return str(const)
    return repr(normalise(resolved))
