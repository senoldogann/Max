"""Typed JSON-schema walking helpers for the contract classifier."""

from maxd.json_types import JsonObject, JsonValue

_IGNORED_KEYS = {"title", "description", "examples"}
_REF_PREFIX = "#/components/schemas/"


def obj(value: JsonValue) -> JsonObject:
    """The value as an object, or an empty object for anything else."""
    return value if isinstance(value, dict) else {}


def arr(value: JsonValue) -> list[JsonValue]:
    """The value as an array, or an empty array for anything else."""
    return value if isinstance(value, list) else []


def resolve(schema: JsonValue, components: JsonObject, seen: frozenset[str]) -> JsonValue:
    """Resolve a local ``$ref`` one level, keeping sibling keys."""
    if not isinstance(schema, dict):
        return schema
    ref = schema.get("$ref")
    if not isinstance(ref, str) or not ref.startswith(_REF_PREFIX):
        return schema
    name = ref.removeprefix(_REF_PREFIX)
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
        ref = schema.get("$ref")
        if isinstance(ref, str) and ref.startswith(_REF_PREFIX):
            name = ref.removeprefix(_REF_PREFIX)
            if name in seen:
                return {"type": "object", "x-recursive": True}
            target = components.get(name)
            if isinstance(target, dict):
                merged = dict(target)
                merged.update({k: v for k, v in schema.items() if k != "$ref"})
                return deep_resolve(merged, components, seen | {name})
        return {key: deep_resolve(value, components, seen) for key, value in schema.items()}
    if isinstance(schema, list):
        return [deep_resolve(item, components, seen) for item in schema]
    return schema


def normalise(schema: JsonValue) -> JsonValue:
    """Drop noise keys; sort the set-valued keys."""
    if isinstance(schema, dict):
        out: JsonObject = {
            key: normalise(value) for key, value in schema.items() if key not in _IGNORED_KEYS
        }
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


def body_schema(operation: JsonObject) -> JsonValue:
    """The JSON request-body schema of an operation, or None."""
    content = obj(obj(operation.get("requestBody")).get("content"))
    return obj(content.get("application/json")).get("schema")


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
    resolved = resolve(schema, components, frozenset())
    if isinstance(resolved, dict):
        type_prop = obj(obj(resolved.get("properties")).get("type"))
        const = type_prop.get("const")
        if const:
            return str(const)
        if isinstance(schema, dict):
            ref = schema.get("$ref")
            if isinstance(ref, str):
                return ref.rsplit("/", 1)[-1]
    return repr(normalise(resolved))[:80]


def is_run_event_union(
    schema: JsonObject, members: list[JsonValue], components: JsonObject
) -> bool:
    if obj(schema.get("discriminator")).get("propertyName") == "type":
        return True
    keys = {member_key(member, components) for member in members}
    return bool(keys) and all(key.endswith("Event") for key in keys)
