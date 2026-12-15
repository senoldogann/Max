"""Unit tests: the model walk behind the task 530 guards finds nested
models and every defaulted field a response would publish as optional.
Found in the review of task 530 (finding 2): the first guard patched a
private FastAPI name and could pass without checking anything, so the
walk that replaced it is pinned on toy models here."""

from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from maxd.response_model import ResponseModel
from support.response_models import component_name, marks_sent, models_in, unmarked_defaults


@dataclass(frozen=True)
class _Leaf:
    name: str
    tags: tuple[str, ...] = field(default_factory=tuple)


class _Inner(BaseModel):
    flag: bool = False
    omitted: str | None = Field(default=None, exclude_if=lambda value: value is None)
    leaf: _Leaf


class _Sent(ResponseModel):
    kind: Literal["sent"]
    inner: list[_Inner] = []  # noqa: RUF012 - pydantic copies the default


type _Union = Annotated[_Sent | _Inner, "a union"]


def test_the_walk_reaches_nested_models_through_aliases_and_containers() -> None:
    assert models_in(dict[str, _Union] | None) == {_Sent, _Inner, _Leaf}


def test_a_plain_model_reports_its_always_sent_defaults() -> None:
    """``omitted`` may be left out (``exclude_if``), so only ``flag``."""
    assert unmarked_defaults(_Inner) == ["flag"]
    assert not marks_sent(_Inner)


def test_a_response_model_reports_none() -> None:
    assert marks_sent(_Sent)
    assert unmarked_defaults(_Sent) == []


def test_a_dataclass_reports_every_default() -> None:
    assert unmarked_defaults(_Leaf) == ["tags"]


class _Titled(BaseModel):
    model_config = {"title": "Renamed"}


def test_the_component_name_follows_the_title() -> None:
    assert component_name(_Titled) == "Renamed"
    assert component_name(_Inner) == "_Inner"
