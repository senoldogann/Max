"""Unit tests: per-step timing clocks on steps and the CLI stream (task 690)."""

import json

import pytest

from maxd.agent.tools import step_timing
from maxd.agent.tools.step_timing import (
    StepTiming,
    finish_step,
    note_settle_ms,
    publish_call_timings,
    start_step,
    take_call_timings,
    timing_from_dict,
)
from maxd.providers.base import Done, ToolCall
from maxd.providers.claude_cli.parse import ReplyStream
from maxd.tool_steps import ToolStepEvent, tool_step_from_dict, tool_step_to_dict


def _timed_step(*timings: StepTiming) -> ToolStepEvent:
    return ToolStepEvent(
        call_id="call-1",
        kind="app_act",
        tool="desktop_act",
        target="com.apple.TextEdit",
        outcome="ok",
        reason=None,
        started_at="2026-12-15T00:00:00+00:00",
        duration_ms=40,
        timings=timings,
    )


def test_a_timing_record_is_only_an_index_and_integer_clocks() -> None:
    timing = StepTiming(0, gate_ms=2, dispatch_ms=10, settle_ms=5, model_gap_ms=900, ttft_ms=700)
    data = timing.to_dict()
    assert data == {
        "index": 0,
        "gate_ms": 2,
        "dispatch_ms": 10,
        "settle_ms": 5,
        "model_gap_ms": 900,
        "ttft_ms": 700,
    }
    assert all(value is None or isinstance(value, int) for value in data.values())
    assert all(not isinstance(value, str) for value in data.values())
    assert timing_from_dict(data) == timing


def test_step_timings_ride_the_step_without_changing_steps_without_them() -> None:
    step = _timed_step(StepTiming(0, gate_ms=1, dispatch_ms=2, settle_ms=3))
    data = tool_step_to_dict(step)
    assert data["timings"] == [
        {
            "index": 0,
            "gate_ms": 1,
            "dispatch_ms": 2,
            "settle_ms": 3,
            "model_gap_ms": None,
            "ttft_ms": None,
        }
    ]
    assert tool_step_from_dict(data) == step
    assert "timings" not in tool_step_to_dict(_timed_step())


def test_the_clock_splits_settle_out_of_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    times = iter([10.345])
    monkeypatch.setattr(step_timing, "perf_counter", lambda: next(times))
    clock = start_step(1, gate_ms=4)
    note_settle_ms(120.4)
    assert finish_step(clock, 10.0) == StepTiming(
        index=1, gate_ms=4, dispatch_ms=225, settle_ms=120
    )
    assert not step_timing.timing_active()


def test_call_timings_move_from_handler_to_dispatch() -> None:
    assert take_call_timings() == ()
    publish_call_timings([StepTiming(0, gate_ms=1, dispatch_ms=2, settle_ms=3)])
    assert take_call_timings() == (StepTiming(0, gate_ms=1, dispatch_ms=2, settle_ms=3),)
    assert take_call_timings() == ()


def test_the_cli_stream_gives_the_model_gap_and_per_call_ttft() -> None:
    stream = ReplyStream()
    user: dict[str, object] = {
        "type": "user",
        "timestamp": "2026-12-15T10:00:00.000Z",
        "message": {"content": [{"type": "tool_result", "tool_use_id": "old", "content": "x"}]},
    }
    stream.parse(json.dumps(user))
    start: dict[str, object] = {
        "type": "stream_event",
        "ttft_ms": 700,
        "event": {"type": "message_start", "message": {"id": "m2"}},
    }
    stream.parse(json.dumps(start))
    assistant: dict[str, object] = {
        "type": "assistant",
        "timestamp": "2026-12-15T10:00:01.250Z",
        "message": {
            "id": "m2",
            "content": [
                {
                    "type": "tool_use",
                    "id": "call-2",
                    "name": "mcp__max__desktop_act",
                    "input": {"steps": []},
                }
            ],
        },
    }
    events = stream.parse(json.dumps(assistant))
    [call] = [event for event in events if isinstance(event, ToolCall)]
    assert (call.model_gap_ms, call.ttft_ms) == (1250, 700)
    result: dict[str, object] = {
        "type": "result",
        "is_error": False,
        "result": "",
        "ttft_ms": 800,
        "usage": {"input_tokens": 2, "output_tokens": 3},
    }
    assert stream.parse(json.dumps(result))[-1] == Done(ttft_ms=800)
