"""Run events serialise to JSON and back, with protocol error codes."""

import json
from typing import Literal

import pytest
from pydantic import BaseModel

from maxd.api.responses import ErrorEvent, UsageEvent, run_event_from_json
from maxd.json_types import JsonObject
from maxd.providers.base import Done, Error, TextDelta, ToolCall, Usage, VaultFill
from maxd.providers.events import event_from_dict, event_to_dict


def test_text_delta_round_trip() -> None:
    event = TextDelta(text="Hello")
    assert event_from_dict(event_to_dict(event)) == event
    assert event_to_dict(event) == {"type": "text_delta", "text": "Hello"}


def test_tool_call_round_trip() -> None:
    event = ToolCall(id="call_1", name="search", arguments_json='{"q": "x"}')
    assert event_from_dict(event_to_dict(event)) == event
    assert event_to_dict(ToolCall(id="call_2", name="search")) == {
        "type": "tool_call",
        "id": "call_2",
        "name": "search",
    }


def test_usage_round_trip() -> None:
    event = Usage(input_tokens=3, output_tokens=2)
    assert event_from_dict(event_to_dict(event)) == event
    assert event_to_dict(Usage()) == {
        "type": "usage",
        "input_tokens": None,
        "output_tokens": None,
    }


def test_usage_breakdown_round_trip() -> None:
    event = Usage(
        input_tokens=942,
        output_tokens=8,
        fresh_input_tokens=2,
        cache_read_tokens=10,
        cache_creation_tokens=930,
        num_turns=3,
    )
    assert event_from_dict(event_to_dict(event)) == event
    parsed = run_event_from_json(event_to_dict(event))
    assert isinstance(parsed, UsageEvent)
    assert (parsed.fresh_input_tokens, parsed.cache_read_tokens) == (2, 10)


def test_usage_wire_versions_both_ways() -> None:
    """An old reader takes a new payload; this build reads an old payload as zeros."""

    class LegacyUsageEvent(BaseModel):
        type: Literal["usage"]
        input_tokens: int | None
        output_tokens: int | None

    new_payload = event_to_dict(
        Usage(
            input_tokens=942,
            output_tokens=8,
            fresh_input_tokens=2,
            cache_read_tokens=10,
            cache_creation_tokens=930,
            num_turns=3,
        )
    )
    old = LegacyUsageEvent.model_validate(new_payload)
    assert (old.input_tokens, old.output_tokens) == (942, 8)
    old_payload: JsonObject = {"type": "usage", "input_tokens": 3, "output_tokens": 2}
    parsed = event_from_dict(old_payload)
    assert parsed == Usage(input_tokens=3, output_tokens=2)
    assert isinstance(parsed, Usage)
    assert (
        parsed.fresh_input_tokens,
        parsed.cache_read_tokens,
        parsed.cache_creation_tokens,
        parsed.num_turns,
    ) == (None, None, None, None)


def test_done_round_trip() -> None:
    assert event_from_dict(event_to_dict(Done())) == Done()
    assert event_to_dict(Done()) == {"type": "done"}


def test_error_codes_round_trip() -> None:
    for code in (
        "auth",
        "entitlement",
        "quota",
        "reset",
        "transient",
        "malformed",
        "unavailable",
    ):
        event = Error(code=code, message="failed")
        assert event_from_dict(event_to_dict(event)) == event


def test_quota_error_round_trips_its_reset_time() -> None:
    event = Error(code="quota", message="out of quota", resets_at=1796883000)
    assert event_to_dict(event) == {
        "type": "error",
        "code": "quota",
        "message": "out of quota",
        "resets_at": 1796883000,
    }
    assert event_from_dict(event_to_dict(event)) == event
    with pytest.raises(ValueError, match="must be an integer or null"):
        event_from_dict(
            {"type": "error", "code": "quota", "message": "out of quota", "resets_at": "soon"}
        )
    with pytest.raises(ValueError, match="must be an integer or null"):
        event_from_dict(
            {"type": "error", "code": "quota", "message": "out of quota", "resets_at": True}
        )


def test_quota_error_event_carries_its_reset_time_as_detail() -> None:
    stored = {
        "type": "error",
        "code": "quota",
        "message": "the Claude five-hour limit is used up",
        "resets_at": 1796883000,
    }
    parsed = run_event_from_json(dict(stored))
    assert isinstance(parsed, ErrorEvent)
    assert parsed.resets_at == 1796883000
    assert parsed.error_detail is not None
    assert parsed.error_detail.kind == "quota"
    assert parsed.error_detail.resets_at == 1796883000


def test_vault_fill_round_trip() -> None:
    event = VaultFill(
        ref="vault_abc", kind="password", host="shop.example", field_role="textbox", length=16
    )
    assert event_from_dict(event_to_dict(event)) == event
    assert event_to_dict(event) == {
        "type": "vault_fill",
        "ref": "vault_abc",
        "kind": "password",
        "host": "shop.example",
        "field_role": "textbox",
        "length": 16,
    }
    # The trail records the length, never the value.
    assert "s3cret" not in json.dumps(event_to_dict(event))


def test_vault_fill_length_must_be_an_integer() -> None:
    with pytest.raises(ValueError, match="must be an integer"):
        event_from_dict(
            {
                "type": "vault_fill",
                "ref": "vault_abc",
                "kind": "password",
                "host": "shop.example",
                "field_role": "textbox",
                "length": "sixteen",
            }
        )


def test_unknown_event_type_rejected() -> None:
    with pytest.raises(ValueError, match="unknown event type"):
        event_from_dict({"type": "mystery"})


def test_unknown_error_code_rejected() -> None:
    with pytest.raises(ValueError, match="unknown error code"):
        event_from_dict({"type": "error", "code": "nope", "message": "x"})


def test_malformed_fields_rejected() -> None:
    with pytest.raises(ValueError, match="must be a string"):
        event_from_dict({"type": "text_delta", "text": 7})
    with pytest.raises(ValueError, match="must be an integer or null"):
        event_from_dict({"type": "usage", "input_tokens": "three"})


def test_every_event_kind_matches_the_published_schema() -> None:
    events = (
        TextDelta(text="Hi"),
        ToolCall(id="call_1", name="search"),
        ToolCall(id="call_2", name="search", arguments_json='{"q": "x"}'),
        Usage(),
        Usage(input_tokens=3, output_tokens=2),
        Done(),
        Error(code="quota", message="out of quota"),
        VaultFill(
            ref="vault_abc",
            kind="password",
            host="shop.example",
            field_role="textbox",
            length=16,
        ),
    )
    for event in events:
        stored = event_to_dict(event)
        assert run_event_from_json(stored).model_dump(exclude_unset=True) == stored
