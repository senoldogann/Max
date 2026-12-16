"""The committed OpenAPI resolves every ref at the root and describes
attachment bodies and replay answers as bytes, not JSON (task 757)."""

import json
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject, JsonValue

REPO = Path(__file__).parents[3]
BINARY = {"type": "string", "format": "binary"}


def _object(value: JsonValue) -> JsonObject:
    assert isinstance(value, dict), f"expected an object, got {value!r}"
    return value


def _document() -> JsonObject:
    return cast(JsonObject, json.loads((REPO / "engine" / "openapi.json").read_text("utf-8")))


def _refs(value: JsonValue) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        ref = value.get("$ref")
        if isinstance(ref, str):
            found.append(ref)
        for item in value.values():
            found += _refs(item)
    elif isinstance(value, list):
        for item in value:
            found += _refs(item)
    return found


def _operation(document: JsonObject, path: str, method: str) -> JsonObject:
    return _object(_object(_object(document["paths"])[path])[method])


def test_every_openapi_ref_resolves_under_components_schemas() -> None:
    document = _document()
    schemas = _object(_object(document["components"])["schemas"])
    refs = _refs(document)
    assert refs
    for ref in refs:
        assert ref.startswith("#/components/schemas/"), ref
        assert ref.removeprefix("#/components/schemas/") in schemas, ref
    save = _operation(document, "/v1/secret-requests/{request_id}/save", "post")
    content = _object(_object(save["requestBody"])["content"])
    schema = _object(_object(content["application/json"])["schema"])
    assert "$defs" not in schema


def test_attachment_read_describes_bytes_not_json() -> None:
    document = _document()
    get = _operation(document, "/v1/attachments/{attachment_id}", "get")
    content = _object(_object(_object(get["responses"])["200"])["content"])
    assert "application/json" not in content
    assert any(_object(media).get("schema") == BINARY for media in content.values())


def test_attachment_upload_describes_raw_body_and_replay() -> None:
    document = _document()
    put = _operation(document, "/v1/attachments/{attachment_id}", "put")
    request_body = _object(put["requestBody"])
    assert request_body.get("required") is True
    content = _object(request_body["content"])
    assert "application/json" not in content
    assert any(_object(media).get("schema") == BINARY for media in content.values())
    responses = _object(put["responses"])
    assert "200" in responses and "201" in responses
    assert _object(responses["200"])["content"] == _object(responses["201"])["content"]
