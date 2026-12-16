"""History retention and presentation regressions from the audit in task 784."""

import pytest

from maxd.agent.history import (
    HISTORY_BUDGET_CHARS,
    HistoryTurn,
    build_history,
    render_turn,
)
from maxd.attachments.records import PromptAttachment


def _turns(count: int, size: int) -> list[HistoryTurn]:
    return [
        HistoryTurn(
            f"m{index}",
            "assistant" if index % 2 else "user",
            f"Turn {index}: ".ljust(size, "x"),
        )
        for index in range(count)
    ]


@pytest.mark.parametrize(("size", "keep_newest"), [(1_900, 12), (650, 35)])
def test_requested_newest_turns_win_over_the_summary(size: int, keep_newest: int) -> None:
    """Task 784: a full summary displaced newest turns even when they fit."""
    turns = _turns(101, size)

    window = build_history(turns, None, None, keep_newest=keep_newest)

    assert window.messages[-keep_newest:] == [render_turn(turn) for turn in turns[-keep_newest:]]
    assert window.summary_through == turns[-keep_newest - 1].id
    assert sum(len(message.text) for message in window.messages) <= HISTORY_BUDGET_CHARS

    fewer = build_history(turns, None, None, keep_newest=1)
    assert window.summary_through != fewer.summary_through


def test_a_long_newer_turn_excludes_only_older_turns_that_do_not_fit() -> None:
    """Task 784: the largest fitting newest suffix takes priority over the summary."""
    older, recent, latest = _turns(3, 400)
    stub = PromptAttachment("file", "text", "note.txt", "text/plain", 10, None)
    recent = HistoryTurn(recent.id, recent.role, recent.text, "- tool -> result", (stub,))

    window = build_history([older, recent, latest], None, None, budget=900)

    assert window.messages == [render_turn(recent), render_turn(latest)]
    assert window.summary is not None and window.summary_through == older.id


def test_old_watermark_cannot_hide_a_newly_reserved_tail() -> None:
    """Task 784: a prior valid prefix can cover some of the newly requested tail."""
    turns = _turns(101, 1_900)
    earlier = build_history(turns, None, None, keep_newest=1)
    assert earlier.summary_through == "m91"

    window = build_history(turns, earlier.summary, earlier.summary_through)

    assert window.messages[-12:] == [render_turn(turn) for turn in turns[-12:]]
    assert window.summary is not None and "Turn 89:" not in window.summary
    assert window.summary_through == "m88"
    assert window.folded
    replayed = build_history(turns, window.summary, window.summary_through)
    assert replayed.messages == window.messages
    assert not replayed.folded


@pytest.mark.parametrize("has_watermark", [False, True])
@pytest.mark.parametrize("length", [23_999, 24_000, 24_001])
def test_summary_does_not_overrun_a_near_limit_owner_turn(has_watermark: bool, length: int) -> None:
    """Task 784: a long newest message got pushed over the cap by its summary."""
    older = _turns(100, 1_900)
    latest = HistoryTurn("latest", "user", "z" * length, current=True)
    full_summary = "- assistant: " + "s" * 200 if has_watermark else None
    through = older[-1].id if has_watermark else None

    window = build_history([*older, latest], full_summary, through)

    assert window.messages == [render_turn(latest)]
    assert window.summary is not None and window.summary_through == older[-1].id
    if has_watermark:
        assert window.summary == full_summary and not window.folded
    else:
        assert window.folded


def test_clipping_the_summary_keeps_full_stored_summary_and_prefers_tool_lines() -> None:
    """Task 784: the summary shown to a provider needs its own remaining-space limit."""
    old, latest = _turns(2, 1_900)
    fact = "- assistant: [tools: saved fact]"
    plain = "- user: " + "p" * 500
    stored = f"{fact}\n{plain}"

    window = build_history([old, latest], stored, old.id, budget=2_025)

    presented, verbatim = window.messages
    assert presented.text.startswith("[Summary of earlier turns")
    assert fact in presented.text and plain not in presented.text
    assert len(presented.text) + len(verbatim.text) <= 2_025
    assert verbatim == render_turn(latest)
    assert (window.summary, window.summary_through, window.folded) == (stored, old.id, False)
