"""Unit tests: which earlier files a run still resends, and which become a stub.

The CLI keeps no session, so each run rebuilds the conversation. The current
turn's files always go; earlier ones go newest first while the per-run budget
allows (docs/composer-attachments.md, "Earlier turns").
"""

import pytest

from maxd.attachments.budget import BudgetItem, plan_resend


def _message(turn: int, *sizes: int) -> list[BudgetItem]:
    return [BudgetItem(f"t{turn}-a{index}", size) for index, size in enumerate(sizes)]


def _ids(messages: list[list[BudgetItem]]) -> list[str]:
    return [item.attachment_id for message in messages for item in message]


def test_a_run_without_attachments_plans_nothing() -> None:
    assert plan_resend([[]], 0, 100) == frozenset()


def test_the_latest_turn_is_always_included_even_over_the_budget() -> None:
    latest = _message(0, 80, 80)
    assert plan_resend([latest], 0, 100) == {item.attachment_id for item in latest}


def test_earlier_files_go_newest_first_and_the_rest_are_stubbed() -> None:
    history = [_message(0, 40), _message(1, 40), _message(2, 40)]
    included = plan_resend(history, 2, 100)
    assert included == {"t2-a0", "t1-a0"}
    assert "t0-a0" not in included


def test_a_file_that_no_longer_fits_does_not_block_a_smaller_older_one() -> None:
    """The budget is spent file by file, not message by message."""
    history = [_message(0, 10), _message(1, 70), _message(2, 30)]
    included = plan_resend(history, 2, 99)
    assert "t0-a0" in included
    assert "t1-a0" not in included


def test_every_file_of_the_latest_turn_is_kept_in_order() -> None:
    latest = _message(1, 5, 5, 5)
    assert plan_resend([_message(0, 5), latest], 1, 15) == set(_ids([latest]))


def test_a_history_that_does_not_end_where_it_says_is_refused() -> None:
    with pytest.raises(ValueError, match="no message"):
        _ = plan_resend([], 0, 100)
    with pytest.raises(ValueError, match="not in the history"):
        _ = plan_resend([_message(0, 1)], 1, 100)
