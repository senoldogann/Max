"""Unit tests: contract classifier, PR #333 re-check round 4
(task 365). The union side's own top-level keys in the one-sided
branch, and the discriminator check on a plain schema."""

from typing import cast

from pydantic import BaseModel, Field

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


def test_an_unchanged_key_beside_a_one_sided_union_is_not_reported() -> None:
    """Task 472 item 1: ``deprecated`` unchanged while the field
    becomes nullable reported unclassified twice (both pairs),
    although only the nullability changed. Only keys beside the
    union that differ are reported."""
    base = post(required({"mode": {"type": "string", "deprecated": True}}))
    head = post(
        required(
            {
                "mode": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "deprecated": True,
                }
            }
        )
    )
    assert {item.detail for item in classify(base, head, NO_OPEN)} == {
        "POST /v1/things request.mode: became nullable"
    }
    assert {item.detail for item in classify(head, base, NO_OPEN)} == {
        "POST /v1/things request.mode: became non-nullable"
    }
    # The same for an unchanged ``format`` beside the union.
    base = post(required({"mode": {"type": "string", "format": "date-time"}}))
    head = post(
        required(
            {
                "mode": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "format": "date-time",
                }
            }
        )
    )
    assert {item.detail for item in classify(base, head, NO_OPEN)} == {
        "POST /v1/things request.mode: became nullable"
    }


def test_an_unchanged_deprecated_beside_a_union_in_the_real_shape() -> None:
    """Task 472 item 1, the real Pydantic shape: ``deprecated``
    sits beside ``anyOf`` exactly as ``default`` does."""

    class Before(BaseModel):
        mode: str = Field(default="fast", deprecated=True)

    class After(BaseModel):
        mode: str | None = Field(default="fast", deprecated=True)

    base = post(cast(JsonObject, Before.model_json_schema()))
    head = post(cast(JsonObject, After.model_json_schema()))
    assert {item.detail for item in classify(base, head, NO_OPEN)} == {
        "POST /v1/things request.mode: became nullable"
    }
    assert {item.detail for item in classify(head, base, NO_OPEN)} == {
        "POST /v1/things request.mode: became non-nullable"
    }


def test_a_changed_key_beside_a_one_sided_union_is_still_reported() -> None:
    """Task 472 item 1: a key beside the union whose value differs
    from the plain side's is still unclassified, not filtered out
    with the unchanged ones."""
    base = post(required({"mode": {"type": "string", "deprecated": False}}))
    head = post(
        required(
            {
                "mode": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "deprecated": True,
                }
            }
        )
    )
    assert both(base, head) == {
        OLD_APP: {"compatible", "unclassified"},
        NEW_APP: {"breaking", "unclassified"},
    }


def test_a_null_valued_key_beside_a_one_sided_union_is_reported() -> None:
    """Task 472 review, finding 1: ``const: null`` beside the union
    makes the field accept only null, which breaks an installed app
    that sends a string. Read with ``.get`` alone, the key compared
    equal to the plain side's missing one and only "became
    nullable" was reported. A null value is not a missing key: for
    either union keyword, for an extension key, in both directions."""
    plain: JsonObject = {"type": "string"}
    for read_key in ("anyOf", "oneOf"):
        for key in ("const", "x-max"):
            union: JsonObject = {read_key: [{"type": "string"}, {"type": "null"}], key: None}
            base = post(required({"mode": plain}))
            head = post(required({"mode": union}))
            detail = f"POST /v1/things request.mode: {key} beside union (unrecognised)"
            assert detail in {item.detail for item in classify(base, head, NO_OPEN)}, read_key
            assert detail in {item.detail for item in classify(head, base, NO_OPEN)}, read_key


def test_a_null_valued_unknown_key_on_a_plain_schema_is_reported() -> None:
    """The same reading in ``siblings``, on main before task 472:
    a plain schema gaining or losing ``const: null`` was silent."""
    base = post(required({"mode": {"type": "string"}}))
    head = post(required({"mode": {"type": "string", "const": None}}))
    detail = "POST /v1/things request.mode: const changed (unrecognised)"
    assert detail in {item.detail for item in classify(base, head, NO_OPEN)}
    assert detail in {item.detail for item in classify(head, base, NO_OPEN)}
