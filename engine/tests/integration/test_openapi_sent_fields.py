"""Every response field the engine always sends is required in
``engine/openapi.json``, and no response model is read from a request
(task 530).

Found by the board: ``ScheduleOut.required`` left out six fields the
engine always sends. ``ResponseModel`` fixes a model; the guard fails
when a model the app answers with has a defaulted field it would publish
as optional, because it lacks the setting and the field has no
``exclude_if``. The models come from each route's public fields
(support.response_models), not from swapping FastAPI's schema generator:
the review of task 530 (finding 2) found that a patched private name can
silently stop applying, and the guard would then pass without checking.
So the walk also has to account for every object component a response
reaches in the served schema, or the guard fails.
"""

from pathlib import Path
from typing import cast

from fastapi import FastAPI

from maxd.api import create_app
from maxd.api.responses import ErrorEvent, MessageOut, VersionOut
from maxd.json_types import JsonObject, JsonValue
from maxd.schedules.models import ScheduleOut
from maxd.settings import Settings
from support import response_models as _m

#: FastAPI's own 422 body; no route declares it.
_FASTAPI_COMPONENTS = frozenset({"HTTPValidationError", "ValidationError"})


def _app(tmp_path: Path) -> FastAPI:
    return create_app(Settings(data_dir=tmp_path), None)


def _refs(value: JsonValue, components: JsonObject, reached: set[str]) -> None:
    if isinstance(value, dict):
        ref = value.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[1]
            if name not in reached:
                reached.add(name)
                _refs(components[name], components, reached)
        for item in value.values():
            _refs(item, components, reached)
    elif isinstance(value, list):
        for item in value:
            _refs(item, components, reached)


def _response_components(schema: JsonObject) -> set[str]:
    """The object components any response of the served schema reaches."""
    components = cast(JsonObject, cast(JsonObject, schema["components"])["schemas"])
    reached: set[str] = set()
    for operations in cast(JsonObject, schema["paths"]).values():
        for operation in cast(JsonObject, operations).values():
            _refs(cast(JsonObject, operation).get("responses"), components, reached)
    return {
        name
        for name in reached - _FASTAPI_COMPONENTS
        if "properties" in cast(JsonObject, components[name])
    }


def test_the_walk_finds_every_model_a_response_reaches(tmp_path: Path) -> None:
    """The guard below checks only what this walk finds, so the walk must
    cover the served schema: a response component it misses fails here."""
    app = _app(tmp_path)
    found = _m.response_models(app)
    assert {ScheduleOut, VersionOut, MessageOut, ErrorEvent} <= found
    missing = _response_components(cast(JsonObject, app.openapi())) - {
        _m.component_name(model) for model in found
    }
    assert not missing, f"response components the model walk does not reach: {sorted(missing)}"


def test_every_always_sent_response_field_is_required(tmp_path: Path) -> None:
    unmarked = {
        model.__name__: fields
        for model in _m.response_models(_app(tmp_path))
        if (fields := _m.unmarked_defaults(model))
    }
    assert not unmarked, (
        "response models publish always-sent fields as optional in openapi.json; "
        f"base them on maxd.response_model.ResponseModel: {unmarked}"
    )


def test_no_response_model_is_read_from_a_request(tmp_path: Path) -> None:
    """Review of task 530, finding 6: a model with the setting used in
    both directions has two different schemas, so FastAPI splits its
    component into ``-Input`` and ``-Output`` and the gate sees renamed
    components. Give the request its own model instead."""
    app = _app(tmp_path)
    both = sorted(model.__name__ for model in _m.request_models(app) if _m.marks_sent(model))
    assert not both, f"response models read from a request body: {both}"
    names = cast(JsonObject, cast(JsonObject, app.openapi()["components"])["schemas"])
    split = sorted(name for name in names if name.endswith(("-Input", "-Output")))
    assert not split, f"components split by direction: {split}"
