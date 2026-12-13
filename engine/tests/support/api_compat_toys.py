"""Toy OpenAPI schemas for the contract classifier tests (task 365)."""

from maxd.json_types import JsonObject, JsonValue
from support.api_compat import NEW_APP, OLD_APP, classify

NO_OPEN: frozenset[str] = frozenset()


def schema(paths: JsonObject, components: JsonObject) -> JsonObject:
    return {
        "info": {"title": "Max engine", "version": "0.1.0"},
        "paths": paths,
        "components": {"schemas": components},
    }


def operation(
    response: JsonObject, request: JsonValue, parameters: list[JsonValue] | None
) -> JsonObject:
    operation: JsonObject = {
        "responses": {
            "200": {
                "description": "ok",
                "content": {"application/json": {"schema": response}},
            }
        }
    }
    if request is not None:
        operation["requestBody"] = {"content": {"application/json": {"schema": request}}}
    if parameters is not None:
        operation["parameters"] = list[JsonValue](parameters)
    return operation


def get(response: JsonObject) -> JsonObject:
    return schema({"/v1/things": {"get": operation(response, None, None)}}, {})


def post(request: JsonObject) -> JsonObject:
    return schema({"/v1/things": {"post": operation({"type": "object"}, request, None)}}, {})


def params(parameters: list[JsonValue]) -> JsonObject:
    return schema({"/v1/things": {"get": operation({"type": "object"}, None, parameters)}}, {})


def verdicts(
    baseline: JsonObject, head: JsonObject, open_fields: frozenset[str]
) -> dict[str, set[str]]:
    verdicts: dict[str, set[str]] = {OLD_APP: set(), NEW_APP: set()}
    for difference in classify(baseline, head, open_fields):
        verdicts[difference.pair].add(difference.verdict)
    return verdicts


def both(baseline: JsonObject, head: JsonObject) -> dict[str, set[str]]:
    return verdicts(baseline, head, NO_OPEN)


def object_schema(properties: JsonObject, required: list[str], extra: JsonObject) -> JsonObject:
    return {
        "type": "object",
        "properties": properties,
        "required": list[JsonValue](required),
        **extra,
    }


def required(properties: JsonObject) -> JsonObject:
    return object_schema(properties, sorted(properties), {})


def param(name: str, required: bool, schema: JsonObject) -> JsonObject:
    return {"name": name, "in": "query", "required": required, "schema": schema}


def event(name: str) -> JsonObject:
    return required({"type": {"const": name}, "text": {"type": "string"}})


def union_schema(path: str, method: str, members: list[JsonValue]) -> JsonObject:
    # The real FastAPI shape: discriminator.mapping names each member's
    # component by its type const (round-2 finding 1: without mapping
    # the run-event test passed for the wrong reason).
    mapping: JsonObject = {}
    for member in members:
        if isinstance(member, dict):
            properties = member.get("properties")
            if isinstance(properties, dict):
                type_schema = properties.get("type")
                if isinstance(type_schema, dict):
                    const = type_schema.get("const")
                    if isinstance(const, str):
                        mapping[const] = f"#/components/schemas/{const}_event"
    union: JsonObject = {
        "oneOf": members,
        "discriminator": {"propertyName": "type", "mapping": mapping},
    }
    if method == "get":
        op = operation(union, None, None)
    else:
        op = operation({"type": "object"}, union, None)
    return schema({path: {method: op}}, {})
