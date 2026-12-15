"""Unit tests: ``ResponseModel`` marks every always-sent field required
in its published schema (task 530). Found by the board: a response field
declared with a default read as optional in ``engine/openapi.json``, so
the contract gate could not see the new app require it."""

from pydantic import BaseModel, Field

from maxd.json_types import JsonValue
from maxd.response_model import ResponseModel


class _Plain(BaseModel):
    id: str
    flag: bool = False


class _Sent(ResponseModel):
    id: str
    flag: bool = False
    note: str | None = None
    omitted: str | None = Field(default=None, exclude_if=lambda value: value is None)


def _required(model: type[BaseModel], mode: str) -> list[str]:
    schema = model.model_json_schema(mode="serialization" if mode == "out" else "validation")
    required: JsonValue = schema.get("required", [])
    assert isinstance(required, list)
    return sorted(str(name) for name in required)


def test_a_plain_model_leaves_a_defaulted_field_optional() -> None:
    assert _required(_Plain, "out") == ["id"]


def test_a_response_model_marks_every_always_sent_field_required() -> None:
    assert _required(_Sent, "out") == ["flag", "id", "note"]
    assert "omitted" not in _Sent(id="a").model_dump()


def test_the_validation_schema_is_unchanged() -> None:
    assert _required(_Sent, "in") == ["id"]
