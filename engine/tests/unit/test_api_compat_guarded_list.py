"""The contract gate: an added route passes only when the app calls it behind a capability.

Composer attachments add a route family without changing the API version
(docs/composer-attachments.md, "Routes and API version handling"): the app
hides ``plus`` until ``GET /v1/version`` lists the ``attachments`` feature, so
an old engine never receives one of these calls. The gate pins that promise
for the routes it names, and keeps every other added route breaking for the
new app.
"""

import json
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject
from support.api_compat import GUARDED_ROUTES, NEW_APP, OLD_APP, classify
from support.api_compat_rules import GUARDED_REQUEST_BOUNDS
from support.api_compat_toys import NO_OPEN, both, operation, schema, verdicts

_REPO = Path(__file__).parents[3]


def _with_route(route: str) -> tuple[JsonObject, JsonObject]:
    """The baseline without the route, and HEAD with it."""
    method, path = route.split(" ", 1)
    operation_body = operation({"type": "object"}, None, None)
    head_paths = cast(JsonObject, {path: cast(JsonObject, {method.lower(): operation_body})})
    return schema({}, {}), schema(head_paths, {})


def test_a_capability_guarded_route_is_compatible_for_both_pairs() -> None:
    for route in sorted(GUARDED_ROUTES):
        base, head = _with_route(route)
        assert verdicts(base, head, NO_OPEN) == {
            OLD_APP: {"compatible"},
            NEW_APP: {"compatible"},
        }, route
        details = [item.detail for item in classify(base, head, NO_OPEN)]
        assert any("capability-guarded" in detail for detail in details), route


def test_an_unguarded_added_route_stays_breaking_for_the_new_app() -> None:
    base, head = _with_route("GET /v1/not-guarded")
    assert both(base, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_every_guarded_route_is_one_the_engine_serves() -> None:
    """The list names real routes: a typo would excuse nothing and hide a break."""
    document = cast(JsonObject, json.loads((_REPO / "engine" / "openapi.json").read_text("utf-8")))
    paths = document["paths"]
    assert isinstance(paths, dict)
    for route in sorted(GUARDED_ROUTES):
        method, path = route.split(" ", 1)
        operations = paths[path]
        assert isinstance(operations, dict) and method.lower() in operations, route


def test_the_capability_guarded_routes_are_the_attachment_family() -> None:
    """Only attachments are guarded today; a new entry needs its own app-side guard."""
    assert all(route.endswith("/v1/attachments/{attachment_id}") for route in GUARDED_ROUTES)
    assert len(GUARDED_ROUTES) == 3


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
