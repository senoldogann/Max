"""The Live Activity state derivation and payloads (task 617, scope 1)."""

import pytest

from maxd.notify.live_activity import (
    ATTRIBUTES_TYPE,
    END_DISMISSAL_SECONDS,
    STALE_AFTER_SECONDS,
    LiveActivityState,
    LivePhase,
    content_state,
    derive_live_activity_state,
    start_payload,
    update_payload,
)
from maxd.notify.payloads import fits
from maxd.providers.base import ErrorCode


def test_a_queued_run_is_starting() -> None:
    assert derive_live_activity_state("queued", []) == LiveActivityState("starting")


def test_a_running_run_without_progress_is_starting() -> None:
    assert derive_live_activity_state("running", ["usage"]) == LiveActivityState("starting")


def test_progress_makes_a_running_run_working_and_counts_steps() -> None:
    state = derive_live_activity_state(
        "running", ["text_delta", "tool_call", "tool_step", "tool_step"]
    )
    assert state == LiveActivityState("working", step_count=2)


def test_a_vault_fill_is_not_progress() -> None:
    # A saved password being filled must not announce itself.
    assert derive_live_activity_state("running", ["vault_fill"]).phase == "starting"


@pytest.mark.parametrize(
    "event_type",
    ["text_delta", "tool_call", "tool_step", "recovery_step", "step_refused"],
)
def test_each_progress_event_alone_makes_a_running_run_working(event_type: str) -> None:
    # A refused step counts: the run visibly acted and was refused.
    assert derive_live_activity_state("running", [event_type]).phase == "working"


def test_unknown_or_no_events_leave_a_running_run_starting() -> None:
    assert derive_live_activity_state("running", ["mystery_event"]).phase == "starting"
    assert derive_live_activity_state("running", []) == LiveActivityState("starting")


def test_an_unresolved_approval_asks() -> None:
    state = derive_live_activity_state("running", ["tool_step", "approval_requested"])
    assert state == LiveActivityState("asking", step_count=1, ask_kind="approval")


def test_a_resolved_approval_returns_to_working() -> None:
    state = derive_live_activity_state(
        "running", ["approval_requested", "approval_resolved", "text_delta"]
    )
    assert state.phase == "working"
    assert state.ask_kind is None


def test_the_newest_unresolved_ask_is_the_one_shown() -> None:
    state = derive_live_activity_state(
        "running", ["approval_requested", "secret_requested", "secret_resolved"]
    )
    assert state.ask_kind == "approval"


def test_two_unresolved_asks_show_the_newest_kind() -> None:
    state = derive_live_activity_state("running", ["approval_requested", "secret_requested"])
    assert state == LiveActivityState("asking", ask_kind="secret")


def test_a_resolution_removes_the_newest_ask_of_its_kind() -> None:
    # Removing the oldest approval instead would leave an approval on
    # top; removing the newest leaves the secret card showing.
    state = derive_live_activity_state(
        "running",
        ["approval_requested", "secret_requested", "approval_requested", "approval_resolved"],
    )
    assert state.ask_kind == "secret"


def test_a_resolution_without_a_request_is_ignored() -> None:
    state = derive_live_activity_state("running", ["approval_resolved", "text_delta"])
    assert state.phase == "working"


def test_done_wins_over_an_open_ask() -> None:
    state = derive_live_activity_state("done", ["approval_requested", "done"])
    assert state == LiveActivityState("done")
    assert state.is_terminal


def test_an_interrupted_run_stops_rather_than_fails() -> None:
    state = derive_live_activity_state("error", ["error"], error_code="interrupted")
    assert state.phase == "stopped"


def test_an_error_without_a_code_fails() -> None:
    assert derive_live_activity_state("error", ["tool_step", "error"]).phase == "failed"


@pytest.mark.parametrize("error_code", ["quota", "auth"])
def test_a_non_interrupted_error_code_fails(error_code: ErrorCode) -> None:
    state = derive_live_activity_state("error", ["error"], error_code=error_code)
    assert state.phase == "failed"


@pytest.mark.parametrize(
    ("status", "events", "error_code", "phase"),
    [
        ("error", ["done"], None, "failed"),
        ("error", ["done"], "interrupted", "stopped"),
        ("done", ["error"], None, "done"),
        ("running", ["done"], None, "done"),
        ("running", ["error"], "interrupted", "stopped"),
    ],
)
def test_a_terminal_status_wins_over_terminal_events(
    status: str, events: list[str], error_code: ErrorCode | None, phase: LivePhase
) -> None:
    # Terminal events only fill the lag while the status is non-terminal.
    state = derive_live_activity_state(status, events, error_code=error_code)
    assert state.phase == phase


def test_a_terminal_error_wins_over_an_open_ask() -> None:
    cases: list[tuple[ErrorCode | None, LivePhase]] = [(None, "failed"), ("interrupted", "stopped")]
    for error_code, phase in cases:
        state = derive_live_activity_state(
            "error", ["approval_requested", "error"], error_code=error_code
        )
        assert (state.phase, state.ask_kind) == (phase, None)


def test_an_unknown_run_status_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown run status"):
        derive_live_activity_state("paused", [])


def test_the_content_state_carries_no_text() -> None:
    assert content_state(LiveActivityState("working", step_count=3)) == {
        "phase": "working",
        "stepCount": 3,
    }
    assert content_state(LiveActivityState("asking", ask_kind="secret")) == {
        "phase": "asking",
        "stepCount": 0,
        "askKind": "secret",
    }


def test_a_start_payload_names_the_attributes_type_and_ids_only() -> None:
    payload = start_payload(
        LiveActivityState("starting"), run_id="run-1", conversation_id="conv-1", timestamp=1000
    )
    assert payload == {
        "aps": {
            "timestamp": 1000,
            "event": "start",
            "content-state": {"phase": "starting", "stepCount": 0},
            "attributes-type": ATTRIBUTES_TYPE,
            "attributes": {"runID": "run-1", "conversationID": "conv-1"},
            "input-push-token": 1,
            "alert": {
                "title-loc-key": "Max is working",
                "body-loc-key": "Open Max to see it.",
            },
            "stale-date": 1000 + STALE_AFTER_SECONDS,
        }
    }
    assert fits(payload)


def test_an_update_payload_goes_stale_and_an_end_payload_dismisses() -> None:
    update = update_payload(LiveActivityState("working", step_count=1), timestamp=1000)
    assert update["aps"] == {
        "timestamp": 1000,
        "event": "update",
        "content-state": {"phase": "working", "stepCount": 1},
        "stale-date": 1000 + STALE_AFTER_SECONDS,
    }
    end = update_payload(LiveActivityState("done", step_count=1), timestamp=1000)
    assert end["aps"] == {
        "timestamp": 1000,
        "event": "end",
        "content-state": {"phase": "done", "stepCount": 1},
        "dismissal-date": 1000 + END_DISMISSAL_SECONDS,
    }
    assert fits(update)
    assert fits(end)


def test_stale_and_dismissal_windows_are_fifteen_minutes() -> None:
    assert STALE_AFTER_SECONDS == 900
    assert END_DISMISSAL_SECONDS == 900


def test_a_state_cannot_disagree_with_its_ask_kind() -> None:
    with pytest.raises(ValueError, match="ask_kind"):
        LiveActivityState("asking")
    with pytest.raises(ValueError, match="ask_kind"):
        LiveActivityState("working", ask_kind="approval")
    with pytest.raises(ValueError, match="step_count"):
        LiveActivityState("working", step_count=-1)
