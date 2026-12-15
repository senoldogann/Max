"""Task 333: which endings count as cut off, and the note a resume carries."""

import pytest

from maxd.agent.resume_note import resumable_error, resume_note, summarize_cut_off
from maxd.providers.base import Error, RunEvent, TextDelta, ToolCall
from maxd.providers.events import event_from_dict
from maxd.run_error_detail import INTERRUPTED_MESSAGE, STOPPED_MESSAGE


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("interrupted", INTERRUPTED_MESSAGE),
        ("interrupted", "maxd could not start this run"),
        ("transient", "provider failed"),
        ("timed_out", "Timed out: the reply did not finish within 30 minutes."),
    ],
)
def test_cut_off_endings_are_resumable(code: str, message: str) -> None:
    assert resumable_error(code, message)


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("interrupted", STOPPED_MESSAGE),
        ("quota", "usage window used up"),
        ("reset", "usage window reset"),
        ("auth", "not signed in"),
        ("entitlement", "plan does not allow this"),
        ("unavailable", "Unlock the Mac before using desktop controls."),
        ("malformed", "provider stream was malformed"),
        ("too_late", "skipped as too late"),
    ],
)
def test_refusals_and_owner_stop_are_not_resumable(code: str, message: str) -> None:
    assert not resumable_error(code, message)


def _note(events: list[RunEvent]) -> str:
    return resume_note(summarize_cut_off(events))


def test_note_lists_completed_cut_off_and_outward_steps() -> None:
    note = _note(
        [
            ToolCall("1", "browser_look"),
            ToolCall("2", "browser_act", '{"steps": [{"action": "click", "ref": "e1"}]}'),
            Error("interrupted", INTERRUPTED_MESSAGE),
        ]
    )
    assert "browser_look" in note
    assert "Cut off during: browser_act" in note
    assert "may already have happened" in note
    assert "check" in note and "before repeating" in note
    assert '"ref": "e1"' in note


def test_a_text_delta_after_the_last_tool_means_the_tools_completed() -> None:
    summary = summarize_cut_off(
        [
            ToolCall("1", "desktop_act", '{"steps": []}'),
            TextDelta("Done, I sent"),
            Error("transient", "provider failed"),
        ]
    )
    assert summary.cut_off is None
    assert [step.name for step in summary.completed] == ["desktop_act"]
    assert summary.partial_text == "Done, I sent"
    note = resume_note(summary)
    assert "may already have happened" in note
    assert "Done, I sent" in note


def test_a_read_only_run_says_repeating_is_safe() -> None:
    note = _note([ToolCall("1", "web_search"), Error("transient", "provider failed")])
    assert "No outward action" in note
    assert "may already have happened" not in note


def test_no_steps_yet() -> None:
    summary = summarize_cut_off([Error("interrupted", INTERRUPTED_MESSAGE)])
    assert summary.completed == ()
    assert summary.cut_off is None
    assert not summary.has_outward
    assert "No step had run yet" in resume_note(summary)


def test_an_unknown_tool_counts_as_outward() -> None:
    summary = summarize_cut_off(
        [ToolCall("1", "future_tool"), Error("transient", "provider failed")]
    )
    assert summary.has_outward


def test_a_too_late_error_event_reads_back() -> None:
    """Task 333: the startup retry scan reads every recent scheduled
    failure, including a too-late skip; its stored event must parse."""
    event = event_from_dict({"type": "error", "code": "too_late", "message": "skipped"})
    assert event == Error("too_late", "skipped")
