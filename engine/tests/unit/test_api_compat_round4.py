"""Unit tests: contract classifier, PR #333 re-check round 4
(task 365). The union side's own top-level keys in the one-sided
branch, and the discriminator check on a plain schema."""

from typing import cast

from pydantic import BaseModel

from maxd.json_types import JsonObject
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import NO_OPEN, both, post, required


def test_a_default_beside_a_one_sided_union_is_only_nullable() -> None:
    """Round-4 finding 2(a): Pydantic puts ``default`` beside
    ``anyOf``, not inside the member, so ``str = "fast"`` becoming
    ``str | None = "fast"`` in a request also reported "default
    changed" on patch 401, although the default did not change.
    Both schemas are built with real Pydantic, the shape FastAPI
    emits."""

    class Before(BaseModel):
        mode: str = "fast"

    class After(BaseModel):
        mode: str | None = "fast"

    base = post(cast(JsonObject, Before.model_json_schema()))
    head = post(cast(JsonObject, After.model_json_schema()))
    assert {item.detail for item in classify(base, head, NO_OPEN)} == {
        "POST /v1/things request.mode: became nullable"
    }
    assert {item.detail for item in classify(head, base, NO_OPEN)} == {
        "POST /v1/things request.mode: became non-nullable"
    }


def test_a_new_default_beside_a_one_sided_union_is_reported() -> None:
    """Round-4 finding 2(b): a field with no default in the schema
    (a default_factory) becoming ``str | None = "Europe/Istanbul"``
    never reported the new default on patch 401."""
    base = post(required({"zone": {"type": "string"}}))
    head = post(
        required(
            {
                "zone": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "default": "Europe/Istanbul",
                }
            }
        )
    )
    assert {item.detail for item in classify(base, head, NO_OPEN)} == {
        "POST /v1/things request.zone: became nullable",
        "POST /v1/things request.zone: default changed",
    }


def test_a_format_beside_a_one_sided_union_is_unclassified() -> None:
    """Round-4 finding 2(c), a regression against round 2: a
    ``format`` (or ``deprecated``) appearing beside a one-sided
    union was no longer reported on patch 401."""
    base = post(required({"zone": {"type": "string"}}))
    for key, value in (("format", "date-time"), ("deprecated", True)):
        head = post(
            required(
                {
                    "zone": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                        key: value,
                    }
                }
            )
        )
        assert both(base, head) == {
            OLD_APP: {"compatible", "unclassified"},
            NEW_APP: {"breaking", "unclassified"},
        }, key


def test_a_discriminator_on_a_plain_schema_is_unclassified() -> None:
    """Round-4 nit: the union guard in ``_discriminator`` was
    untested (mutation O7). It is removed, so a discriminator
    appearing on a plain schema, where the classifier cannot read
    it, reports unclassified instead of passing silently."""
    base = post(required({"thing": {"type": "string"}}))
    head = post(
        required(
            {
                "thing": {
                    "type": "string",
                    "discriminator": {"propertyName": "type", "mapping": {}},
                }
            }
        )
    )
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}
