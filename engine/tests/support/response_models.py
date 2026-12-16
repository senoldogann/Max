"""The models an engine app answers with, and the ones it reads.

A model is a pydantic model or a dataclass (``GET /v1/permissions``
answers dataclasses). Found through each served route's public ``APIRoute`` fields: the
``response_model``, every ``responses=`` entry's ``model`` (the run-event
stream declares its union there), and the request body parameters. Every
model nested in a field is included, through ``Annotated``, unions,
containers and ``type`` aliases. Used by the task 530 guards: a response
model with a defaulted field must mark it required in the published
schema, and no such model may be read from a request body.
"""

import dataclasses
from typing import TypeAliasType, cast, get_args, get_type_hints

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel

from support.route_walk import walk_app

#: The pydantic setting ``maxd.response_model.ResponseModel`` carries.
SENT_SETTING = "json_schema_serialization_defaults_required"

#: A pydantic model or a dataclass.
type Model = type[object]


def _model(item: object) -> Model | None:
    if not isinstance(item, type):
        return None
    model = cast(Model, item)
    return model if issubclass(model, BaseModel) or dataclasses.is_dataclass(model) else None


def _nested(item: Model) -> list[object]:
    if issubclass(item, BaseModel):
        return [field.annotation for field in item.model_fields.values()]
    return list(get_type_hints(item).values())


def models_in(annotation: object) -> set[Model]:
    """Every model ``annotation`` names, and every model nested in them."""
    found: set[Model] = set()
    pending: list[object] = [annotation]
    while pending:
        item = pending.pop()
        model = _model(item)
        if isinstance(item, TypeAliasType):
            pending.append(item.__value__)
        elif model is not None:
            if model not in found:
                found.add(model)
                pending.extend(_nested(model))
        else:
            pending.extend(get_args(item))
    return found


def _api_routes(app: FastAPI) -> list[APIRoute]:
    routes: list[APIRoute] = []
    for found in walk_app("engine", app):
        if isinstance(found.route, APIRoute) and found.route not in routes:
            routes.append(found.route)
    return routes


def response_models(app: FastAPI) -> set[Model]:
    """Every model the app's HTTP routes answer with, nested ones included."""
    found: set[Model] = set()
    for route in _api_routes(app):
        found |= models_in(route.response_model)
        for response in route.responses.values():
            found |= models_in(response.get("model"))
    return found


def request_models(app: FastAPI) -> set[Model]:
    """Every model the app's HTTP routes read from a body, nested ones included."""
    found: set[Model] = set()
    for route in _api_routes(app):
        for param in route.dependant.body_params:
            found |= models_in(param.field_info.annotation)
    return found


def marks_sent(model: Model) -> bool:
    """Whether the model publishes every always-sent field as required."""
    return issubclass(model, BaseModel) and model.model_config.get(SENT_SETTING) is True


def unmarked_defaults(model: Model) -> list[str]:
    """The defaulted fields the model sends on every answer but would
    publish as optional: it lacks the setting, and the field has no
    ``exclude_if`` that lets the engine omit it. A dataclass has no such
    setting, so any defaulted field counts."""
    if marks_sent(model):
        return []
    if issubclass(model, BaseModel):
        return sorted(
            name
            for name, field in model.model_fields.items()
            if not field.is_required() and field.exclude_if is None and not field.exclude
        )
    if not dataclasses.is_dataclass(model):
        return []
    return sorted(
        field.name
        for field in dataclasses.fields(model)
        if field.default is not dataclasses.MISSING
        or field.default_factory is not dataclasses.MISSING
    )


def component_name(model: Model) -> str:
    """The name FastAPI gives the model's schema component."""
    title = model.model_config.get("title") if issubclass(model, BaseModel) else None
    return title if isinstance(title, str) else model.__name__
