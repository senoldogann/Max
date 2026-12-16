"""The replace commits under the call's guard (task 322 review, F5).

A timeout that lands after the temp file is written but before the replace
leaves the name as it was; one that lands after the commit is reported as
a change that had begun.
"""

import os
from pathlib import Path

import pytest

from maxd.files.guard import CallCancelled, CallGuard
from maxd.files.held import held_folder, replace_in


def test_a_timeout_before_the_replace_leaves_the_file_as_it_was(tmp_path: Path) -> None:
    target = tmp_path / "plan.md"
    target.write_text("before")
    guard = CallGuard()

    def times_out(_: os.stat_result) -> None:
        # The timeout fires while the new file is being stamped.
        assert not guard.cancel()

    folder = held_folder(tmp_path)
    try:
        with pytest.raises(CallCancelled):
            replace_in(folder, "plan.md", b"after", guard, times_out)
    finally:
        os.close(folder)
    assert target.read_text() == "before"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["plan.md"]


def test_a_timeout_after_the_commit_says_the_change_had_begun(tmp_path: Path) -> None:
    target = tmp_path / "plan.md"
    target.write_text("before")
    guard = CallGuard()
    folder = held_folder(tmp_path)
    try:
        replace_in(folder, "plan.md", b"after", guard, lambda _: None)
    finally:
        os.close(folder)
    assert guard.cancel()
    assert target.read_text() == "after"
