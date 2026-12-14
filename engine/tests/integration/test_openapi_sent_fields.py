"""Every response field the engine always sends is required in
``engine/openapi.json`` (task 530).

Found by the board: ``ScheduleOut.required`` left out six fields the
engine always sends. ``ResponseModel`` fixes a model; this guard fails
when a response model with a defaulted field does not use it, by
generating the schema once more with a generator that marks every
serialization-mode field required unless the engine may omit it
(``exclude_if``), and comparing ``required`` per component.
"""

from pathlib import Path
from typing import cast, override

import fastapi._compat.v2 as fastapi_schema  # pyright: ignore[reportPrivateUsage]
import pytest
from pydantic.json_schema import GenerateJsonSchema
from pydantic_core import core_schema

from maxd.api import create_app
from maxd.json_types import JsonObject, JsonValue
from maxd.settings import Settings


class _SentRequired(fastapi_schema.GenerateJsonSchema):
    @override
    def field_is_required(
        self,
        field: core_schema.ModelField | core_schema.DataclassField | core_schema.TypedDictField,
        total: bool,
    ) -> bool:
        if self.mode == "serialization" and field["type"] != "typed-dict-field":
            return field.get("serialization_exclude_if") is None
        return super().field_is_required(field, total)


def _required(schema: JsonObject) -> dict[str, list[str]]:
    components = cast(JsonObject, cast(JsonObject, schema["components"])["schemas"])
    out: dict[str, list[str]] = {}
    for name, component in components.items():
        required: JsonValue = cast(JsonObject, component).get("required", [])
        out[name] = sorted(str(item) for item in cast(list[JsonValue], required))
    return out


def test_every_always_sent_response_field_is_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    published = _required(cast(JsonObject, create_app(Settings(data_dir=tmp_path), None).openapi()))
    generator: type[GenerateJsonSchema] = _SentRequired
    monkeypatch.setattr(fastapi_schema, "GenerateJsonSchema", generator)
    sent = _required(cast(JsonObject, create_app(Settings(data_dir=tmp_path), None).openapi()))
    missing = {
        name: sorted(set(sent[name]) - set(fields))
        for name, fields in published.items()
        if set(sent.get(name, [])) - set(fields)
    }
    assert not missing, (
        "response models leave always-sent fields optional in openapi.json; "
        f"base them on maxd.response_model.ResponseModel: {missing}"
    )
