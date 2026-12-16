"""Forward-compatible descriptive codes, not forward-compatible decisions (task 885)."""

import pytest

from maxd.json_types import JsonObject, JsonValue
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.tool_steps import TOOL_STEP_ERRORS, ToolStepEvent, tool_step_to_dict


def _step() -> JsonObject:
    return tool_step_to_dict(
        ToolStepEvent("c1", "page_read", "browser_look", None, "failed", "tool_error", "t", 12)
    )


def test_replay_preserves_only_unknown_descriptors() -> None:
    """PR 1024 review: a later writer's code used to abort the entire replay."""
    data = _step()
    data.update(error_code="future_error", reason="future_reason", outcome="future_outcome")
    parsed = event_from_dict(data.copy())
    assert isinstance(parsed, ToolStepEvent)
    assert (parsed.error_code, parsed.reason, parsed.outcome) == ("other", None, "unknown")
    raw = parsed.raw_codes
    assert raw is not None
    assert (raw.error_code, raw.reason, raw.outcome) == (
        "future_error",
        "future_reason",
        "future_outcome",
    )
    assert "future_" not in repr(parsed)
    assert event_to_dict(parsed) == data


@pytest.mark.parametrize("code", TOOL_STEP_ERRORS)
def test_known_cause_is_not_a_fallback(code: str) -> None:
    data = _step()
    data["error_code"] = code
    parsed = event_from_dict(data)
    assert isinstance(parsed, ToolStepEvent)
    assert parsed.error_code == code and parsed.raw_codes is None
    assert event_to_dict(parsed) == data


@pytest.mark.parametrize("field", ["error_code", "reason", "outcome"])
@pytest.mark.parametrize("bad", [True, 7, [], {}, "free text", "word\n", "", "a" * 65])
def test_bad_descriptor_still_fails(field: str, bad: JsonValue) -> None:
    data = _step()
    data[field] = bad
    with pytest.raises(ValueError):
        event_from_dict(data)


@pytest.mark.parametrize("change", [{"kind": "future_kind"}, {"depth": True}, {"outcome": None}])
def test_future_code_does_not_hide_a_bad_step(change: JsonObject) -> None:
    data = _step()
    data["error_code"] = "future_error"
    data.update(change)
    with pytest.raises(ValueError):
        event_from_dict(data)
