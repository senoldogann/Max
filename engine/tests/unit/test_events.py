"""Run events serialise to JSON and back, with protocol error codes."""

import pytest

from maxd.api.responses import run_event_from_json
from maxd.providers.base import (
    Done,
    Error,
    TextDelta,
    ToolCall,
    Usage,
    event_from_dict,
    event_to_dict,
)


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
    )
    for event in events:
        stored = event_to_dict(event)
        assert run_event_from_json(stored).model_dump(exclude_unset=True) == stored
