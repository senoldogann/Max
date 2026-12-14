"""The surface ceiling is parsed from engine/surface-budget/ files."""

import re
from pathlib import Path

import pytest

from support.evals.surface import (
    SURFACE_BUDGET_DIR,
    SURFACE_CEILING_CHARS,
    parse_surface_budget,
    read_surface_budget,
)

_BASE = ("base.txt", "40500\n")
_RAISE = ("591-more-guidance.txt", "+200 task 591: a reason for the raise\n")


def test_the_committed_budget_is_the_ceiling() -> None:
    """No literal total here: a raise adds a file and edits no shared line, so
    two parallel raises never conflict (review-487 finding 1)."""
    assert read_surface_budget(SURFACE_BUDGET_DIR) == SURFACE_CEILING_CHARS


def test_a_base_and_raises_sum_and_a_reduction_subtracts() -> None:
    reduce = ("592-trim.txt", "-50 task 592: a reason for the reduction\n")
    assert parse_surface_budget((_BASE, _RAISE, reduce)) == 40_650


@pytest.mark.parametrize(
    "bad_name,bad_content",
    [
        ("591-bad.txt", "200 task 591: missing sign\n"),
        ("591-bad.txt", "+200 task 591: \n"),
        ("591-bad.txt", "+200 task 591: reason\nsecond line\n"),
        ("591-bad.txt", "+200 task 592: wrong task id\n"),
        ("591-Bad_Name.txt", "+200 task 591: reason\n"),
        ("591-reason.md", "+200 task 591: reason\n"),
        ("591-bad.txt", "+0 task 591: a zero delta\n"),
    ],
)
def test_a_bad_file_raises_with_its_name(bad_name: str, bad_content: str) -> None:
    with pytest.raises(ValueError, match=re.escape(bad_name)):
        parse_surface_budget((_BASE, (bad_name, bad_content)))


def test_a_missing_or_extra_base_raises() -> None:
    with pytest.raises(ValueError, match=r"missing base\.txt"):
        parse_surface_budget((_RAISE,))
    with pytest.raises(ValueError, match=r"extra base\.txt"):
        parse_surface_budget((_BASE, _BASE))


def test_a_bad_base_raises_with_its_name() -> None:
    with pytest.raises(ValueError, match=r"base\.txt"):
        parse_surface_budget((("base.txt", "40_500\n"),))
    with pytest.raises(ValueError, match=r"base\.txt"):
        parse_surface_budget((("base.txt", "0\n"),))


def test_a_total_not_above_zero_raises() -> None:
    reduce = ("592-zero.txt", "-40500 task 592: a reason\n")
    with pytest.raises(ValueError, match=r"not above 0"):
        parse_surface_budget((_BASE, reduce))


def test_a_second_file_for_one_task_raises() -> None:
    copy = ("591-more-guidance-copy.txt", "+200 task 591: a reason for the raise\n")
    with pytest.raises(ValueError, match=r"591-more-guidance-copy\.txt"):
        parse_surface_budget((_BASE, _RAISE, copy))


def test_a_directory_entry_that_is_not_a_file_raises(tmp_path: Path) -> None:
    (tmp_path / "base.txt").write_text("40500\n", encoding="utf-8")
    (tmp_path / "591-nested").mkdir()
    with pytest.raises(ValueError, match=r"591-nested"):
        read_surface_budget(tmp_path)
