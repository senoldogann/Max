"""The live-socket half of the contract classifier (task 391).

Toy live schemas: a message added or removed classifies like a union
member in its direction, and a message present in both compares
field by field through the same rules as an OpenAPI operation.
"""

import copy

from maxd.json_types import JsonObject
from support.api_compat import NEW_APP, OLD_APP, classify_live
from support.api_compat_toys import NO_OPEN, object_schema, required

WATCH: JsonObject = required({"watch": {"enum": ["browser", "desktop"], "type": "string"}})
IDLE: JsonObject = required({"browser_idle": {"type": "boolean"}})


def live(client: JsonObject, server: JsonObject) -> JsonObject:
    return {
        "info": {"title": "Max live-view socket (/v1/live)", "x-max-api-version": 3},
        "client_messages": client,
        "server_messages": server,
        "components": {"schemas": {}},
    }


def verdicts(
    baseline: JsonObject, head: JsonObject, open_fields: frozenset[str] = NO_OPEN
) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {OLD_APP: set(), NEW_APP: set()}
    for difference in classify_live(baseline, head, open_fields):
        found[difference.pair].add(difference.verdict)
    return found


def test_identical_live_schemas_have_no_differences() -> None:
    schema = live({"LiveWatchMessage": WATCH}, {"LiveBrowserIdleMessage": IDLE})
    assert classify_live(schema, copy.deepcopy(schema), NO_OPEN) == []


def test_a_client_message_added_breaks_only_the_new_app() -> None:
    baseline = live({}, {})
    head = live({"LiveWatchMessage": WATCH}, {})
    assert verdicts(baseline, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_client_message_removed_breaks_only_the_old_app() -> None:
    baseline = live({"LiveWatchMessage": WATCH}, {})
    head = live({}, {})
    assert verdicts(baseline, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_server_message_added_breaks_only_the_old_app() -> None:
    baseline = live({}, {})
    head = live({}, {"LiveBrowserIdleMessage": IDLE})
    assert verdicts(baseline, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_server_message_removed_breaks_only_the_new_app() -> None:
    baseline = live({}, {"LiveBrowserIdleMessage": IDLE})
    head = live({}, {})
    assert verdicts(baseline, head) == {OLD_APP: {"compatible"}, NEW_APP: {"breaking"}}


def test_a_new_required_client_field_breaks_the_old_app() -> None:
    baseline = live({"LiveWatchMessage": WATCH}, {})
    head_watch = copy.deepcopy(WATCH)
    properties = head_watch["properties"]
    assert isinstance(properties, dict)
    properties["planted_required"] = {"type": "string"}
    head_watch["required"] = ["watch", "planted_required"]
    head = live({"LiveWatchMessage": head_watch}, {})
    differences = classify_live(baseline, head, NO_OPEN)
    assert verdicts(baseline, head)[OLD_APP] == {"breaking"}
    assert any(
        difference.detail
        == "GET /v1/live client LiveWatchMessage.planted_required: field added (required)"
        for difference in differences
    )


def test_a_new_optional_client_field_is_compatible_when_extras_are_allowed() -> None:
    watch: JsonObject = {"enum": ["browser", "desktop"], "type": "string"}
    baseline = live(
        {"LiveWatchMessage": object_schema({"watch": watch}, ["watch"], {})},
        {},
    )
    head = live(
        {
            "LiveWatchMessage": object_schema(
                {"watch": watch, "quality": {"type": "string"}}, ["watch"], {}
            )
        },
        {},
    )
    assert verdicts(baseline, head) == {OLD_APP: {"compatible"}, NEW_APP: {"compatible"}}


def test_a_removed_server_field_breaks_the_old_app() -> None:
    baseline = live({}, {"LiveBrowserIdleMessage": IDLE})
    head = live({}, {"LiveBrowserIdleMessage": required({})})
    assert verdicts(baseline, head) == {OLD_APP: {"breaking"}, NEW_APP: {"compatible"}}


def test_a_new_server_enum_value_breaks_unless_the_field_is_open() -> None:
    reply = required({"control": {"enum": ["agent", "owner"], "type": "string"}})
    baseline = live({}, {"LiveHandOverReplyMessage": reply})
    grown = copy.deepcopy(reply)
    properties = grown["properties"]
    assert isinstance(properties, dict)
    control = properties["control"]
    assert isinstance(control, dict)
    control["enum"] = ["agent", "owner", "planted"]
    head = live({}, {"LiveHandOverReplyMessage": grown})
    assert verdicts(baseline, head)[OLD_APP] == {"breaking"}
    open_fields = frozenset({"GET /v1/live server LiveHandOverReplyMessage.control"})
    assert verdicts(baseline, head, open_fields) == {
        OLD_APP: {"compatible"},
        NEW_APP: {"compatible"},
    }


def test_an_unrecognised_top_level_section_is_unclassified() -> None:
    baseline = live({}, {})
    head = live({}, {})
    head["planted_section"] = {}
    assert verdicts(baseline, head) == {
        OLD_APP: {"unclassified"},
        NEW_APP: {"unclassified"},
    }
