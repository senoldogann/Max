"""Unit tests: contract classifier, PR #333 re-check round 3
(task 365). Findings 1 and 3, and the discriminator guard for
mutation N8, so each rule is pinned by a test that fails when the
rule is deleted."""

from maxd.json_types import JsonObject
from support.api_compat import NEW_APP, OLD_APP, classify
from support.api_compat_toys import NO_OPEN, both, get, required


def test_a_nullable_field_with_format_and_limits_is_only_nullable() -> None:
    """Round-3 finding 1: a plain field carrying format/maxLength
    made nullable (and back) also reported those keys unclassified
    on patch 397, so an ordinary model change could not ship even
    with a bump."""
    plain: JsonObject = {"type": "string", "format": "date-time", "maxLength": 120}
    base = get(required({"title": plain}))
    head = get(required({"title": {"anyOf": [plain, {"type": "null"}]}}))
    assert {item.detail for item in classify(base, head, NO_OPEN)} == {
        "GET /v1/things response 200.title: became nullable"
    }
    assert {item.detail for item in classify(head, base, NO_OPEN)} == {
        "GET /v1/things response 200.title: became non-nullable"
    }


def test_a_changed_one_of_beside_an_any_of_is_unclassified() -> None:
    """Round-3 finding 3 (probe P19): both sides carry anyOf and
    oneOf and the oneOf changes; the union rule reads only the
    anyOf, so this gave 0 differences on patch 397."""
    base = get(
        required(
            {
                "thing": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "oneOf": [{"type": "string"}],
                }
            }
        )
    )
    head = get(
        required(
            {
                "thing": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "oneOf": [{"type": "integer"}],
                }
            }
        )
    )
    assert both(base, head) == {OLD_APP: {"unclassified"}, NEW_APP: {"unclassified"}}


def test_a_discriminator_beside_a_one_sided_union_is_unclassified() -> None:
    """Round-3 mutation N8 guard: the discriminator check must run
    when exactly one side is a union, not only when both are."""
    base = get(required({"thing": {"type": "string"}}))
    head = get(
        required(
            {
                "thing": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "discriminator": {"propertyName": "type", "mapping": {}},
                }
            }
        )
    )
    assert both(base, head) == {
        OLD_APP: {"breaking", "unclassified"},
        NEW_APP: {"compatible", "unclassified"},
    }
