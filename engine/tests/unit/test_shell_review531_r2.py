"""Round-2 re-review findings on the shell tools (PR #531, review-531-r2).

The round-1 fix decided where a zsh comment starts with Python's
``str.isspace()``, but zsh splits words on space and tab only: after any
other Unicode space a ``#`` is part of the word, so a writer hidden behind
it was classified safe.
"""

import pytest

from maxd.shell.classify import classify_shell


@pytest.mark.parametrize(
    "separator", ["\u00a0", "\v", "\f", "\x1c", "\x1f", "\x85", "\u2028"]
)
@pytest.mark.parametrize("program", ["xxd -g{sep}#x in out", "uniq -c{sep}#x in out"])
def test_a_hash_after_a_non_zsh_space_is_no_comment(program: str, separator: str) -> None:
    """review-531-r2 (medium, found by the round-2 review of PR #531):
    ``xxd -g<NBSP>#x in out`` was classified safe while zsh writes ``out``,
    because the comment rule treated every Unicode space as a word break."""
    command = program.format(sep=separator)
    assert classify_shell(command).kinds == frozenset({"run_commands"})


def test_a_real_comment_after_a_space_or_tab_still_reads_as_one() -> None:
    """review-531-r2: the plain comment form keeps working."""
    assert classify_shell("sort a # note").kinds == frozenset({"safe"})
    assert classify_shell("sort a\t# note").kinds == frozenset({"safe"})
