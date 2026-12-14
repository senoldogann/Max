"""The contract gate: a widened request bound passes only on a feature-guarded field.

Composer attachments let ``text`` be empty beside ``attachment_ids`` without
changing the API version: the app sends the wider value only after
``GET /v1/version`` listed ``attachments`` (docs/composer-attachments.md). The
gate excuses that one field by name and keeps every other widened request
bound breaking for the new app (review M4). Added routes have their own list,
``guarded-routes.json`` in MaxKit (support.api_compat_guarded, task 526).
"""

import json
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject
from support.api_compat_rules import GUARDED_REQUEST_BOUNDS

_REPO = Path(__file__).parents[3]


def test_every_guarded_request_bound_is_a_field_the_engine_serves() -> None:
    """Review M4: the bound exemption names one real request field, nothing wider."""
    document = cast(JsonObject, json.loads((_REPO / "engine" / "openapi.json").read_text("utf-8")))
    paths = cast(JsonObject, document["paths"])
    schemas = cast(JsonObject, cast(JsonObject, document["components"])["schemas"])
    assert (
        frozenset({"POST /v1/conversations/{conversation_id}/messages request.text"})
        == GUARDED_REQUEST_BOUNDS
    )
    for entry in GUARDED_REQUEST_BOUNDS:
        route, field = entry.split(" request.")
        method, path = route.split(" ", 1)
        operation = cast(JsonObject, cast(JsonObject, paths[path])[method.lower()])
        content = cast(JsonObject, cast(JsonObject, operation["requestBody"])["content"])
        reference = cast(
            str, cast(JsonObject, cast(JsonObject, content["application/json"])["schema"])["$ref"]
        )
        body = cast(JsonObject, schemas[reference.rsplit("/", 1)[1]])
        assert field in cast(JsonObject, body["properties"]), entry
