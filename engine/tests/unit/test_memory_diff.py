"""The bounded line diff behind the memory approval card."""

import pytest

from maxd.memory import diff
from maxd.memory.diff import (
    MAX_COMPARED_BYTES,
    MAX_COMPARED_LINES,
    LineChange,
    LineCounts,
    change_counts,
    line_change,
)


def test_a_small_edit_in_a_long_file_is_found_past_the_shared_lines() -> None:
    before = "".join(f"- fact {i}\n" for i in range(1000))
    after = before.replace("- fact 500\n", "- fact five hundred\n")
    assert line_change(before, after) == LineChange(("- fact five hundred",), ("- fact 500",))


class _MatcherCalledError(AssertionError):
    pass


def _refuse_matcher(*_args: object, **_kwargs: object) -> None:
    raise _MatcherCalledError("the matcher ran on text too large to compare")


def test_repeated_lines_that_would_freeze_the_matcher_return_counts_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # SequenceMatcher took about 60 s on two such 1000-line texts, so these
    # must be answered by the caps without the matcher running at all.
    monkeypatch.setattr(diff, "SequenceMatcher", _refuse_matcher)
    cases = [
        ("x\n" * 1000, "x\ny\n" * 500),
        ("a\nb\nc\n" * 333, "a\nc\nb\n" * 333),
        ("a\nb\n" * 500, "a\n" * 1000),
    ]
    for before, after in cases:
        change = line_change(before, after)
        assert isinstance(change, LineCounts)
        assert change_counts(change).endswith("too large to compare")


def test_the_caps_bound_both_lines_and_bytes() -> None:
    lines = "".join(f"line {i}\n" for i in range(MAX_COMPARED_LINES + 1))
    assert line_change("", lines) == LineCounts(0, MAX_COMPARED_LINES + 1)
    huge = "x" * (MAX_COMPARED_BYTES + 1)
    assert line_change("a\n", huge) == LineCounts(1, 1)
    assert isinstance(line_change("", lines.split("\n", 1)[1]), LineChange)
