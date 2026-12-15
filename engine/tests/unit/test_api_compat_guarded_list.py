"""The contract gate: guarded request entries pass only for the named field.

Composer attachments let ``text`` be empty beside ``attachment_ids`` without
changing the API version: the app sends the wider value only after
``GET /v1/version`` listed ``attachments`` (docs/composer-attachments.md). The
approval decision's ``always_allow_site`` is the added-field twin: encoded
only when true and behind the feature of the same name (task 246). The gate
excuses those fields by name and keeps every other widened bound or added
field breaking for the new app (review M4). Added routes have their own list,
``guarded-routes.json`` in MaxKit (support.api_compat_guarded, task 526).
"""

import json
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject
from support.api_compat_rules import GUARDED_REQUEST_BOUNDS, GUARDED_REQUEST_FIELDS

_REPO = Path(__file__).parents[3]


def test_every_guarded_request_entry_is_a_field_the_engine_serves() -> None:
    """Review M4: each exemption names one real request field, nothing wider."""
    document = cast(JsonObject, json.loads((_REPO / "engine" / "openapi.json").read_text("utf-8")))
    paths = cast(JsonObject, document["paths"])
    schemas = cast(JsonObject, cast(JsonObject, document["components"])["schemas"])
    assert (
        frozenset({"POST /v1/conversations/{conversation_id}/messages request.text"})
        == GUARDED_REQUEST_BOUNDS
    )
    assert (
        frozenset({"POST /v1/approvals/{approval_id}/decision request.always_allow_site"})
        == GUARDED_REQUEST_FIELDS
    )
    for entry in GUARDED_REQUEST_BOUNDS | GUARDED_REQUEST_FIELDS:
        route, field = entry.split(" request.")
        method, path = route.split(" ", 1)
        operation = cast(JsonObject, cast(JsonObject, paths[path])[method.lower()])
        content = cast(JsonObject, cast(JsonObject, operation["requestBody"])["content"])
        reference = cast(
            str, cast(JsonObject, cast(JsonObject, content["application/json"])["schema"])["$ref"]
        )
        body = cast(JsonObject, schemas[reference.rsplit("/", 1)[1]])
        assert field in cast(JsonObject, body["properties"]), entry
