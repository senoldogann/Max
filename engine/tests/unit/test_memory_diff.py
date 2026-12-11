"""The bounded line diff behind the memory approval card."""

import time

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


def test_repeated_lines_that_would_freeze_the_matcher_return_counts_fast() -> None:
    # SequenceMatcher took about 60 s on two such 1000-line texts.
    cases = [
        ("x\n" * 1000, "x\ny\n" * 500),
        ("a\nb\nc\n" * 333, "a\nc\nb\n" * 333),
        ("a\nb\n" * 500, "a\n" * 1000),
    ]
    for before, after in cases:
        started = time.perf_counter()
        change = line_change(before, after)
        assert time.perf_counter() - started < 1.0
        assert isinstance(change, LineCounts)
        assert change_counts(change).endswith("too large to compare")


def test_the_caps_bound_both_lines_and_bytes() -> None:
    lines = "".join(f"line {i}\n" for i in range(MAX_COMPARED_LINES + 1))
    assert line_change("", lines) == LineCounts(0, MAX_COMPARED_LINES + 1)
    huge = "x" * (MAX_COMPARED_BYTES + 1)
    assert line_change("a\n", huge) == LineCounts(1, 1)
    assert isinstance(line_change("", lines.split("\n", 1)[1]), LineChange)
