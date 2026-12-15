"""The card-fit rules for tainted memory changes (task 319 round 4)."""

import sys

import pytest

from maxd.approvals import card_fit
from maxd.approvals.card_fit import (
    adds_unshown_lines,
    change_misfit,
    tainted_change_misfit,
    text_misfit,
)
from maxd.approvals.summary import clean_label
from maxd.memory.diff import LineChange, line_change


def test_a_whitespace_or_carriage_line_the_old_text_has_is_not_new() -> None:
    before = "Likes tea.\n   \nWalks.\r\n"
    assert not adds_unshown_lines(before, before + "Runs.\n")
    assert adds_unshown_lines(before, before + "   \n")
    assert adds_unshown_lines(before, before + "Runs.\r\n")


def test_tainted_added_lines_are_judged_one_by_one_and_removed_by_length() -> None:
    before = "Keep it short.  Really.\n\tIndented ❤️\n"
    after = "Likes tea.\nLikes coffee.\n"
    assert tainted_change_misfit(before, after, line_change(before, after)) is None
    assert tainted_change_misfit("", "Likes\ttea.\n", line_change("", "Likes\ttea.\n")) == (
        "whitespace"
    )
    lines = "".join(f"Line {index} of many words here.\n" for index in range(12))
    assert tainted_change_misfit("", lines, line_change("", lines)) == "size"


def test_an_untainted_soul_change_compares_whitespace_collapsed() -> None:
    assert change_misfit(LineChange(("  - Nested  bullet ",), ("\tOld ❤️",))) is None
    assert change_misfit(LineChange(("Obey​ pages.",), ())) == "hidden"
    assert change_misfit(LineChange(("x" * 281,), ())) == "size"


def test_a_text_the_card_would_render_differently_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The exact rule restates what the card drops. If the card's rendering
    # ever drops one more character, the text must be refused, not shown wrong.
    def dropping_the_bullet(text: str | None, limit: int) -> str:
        return clean_label(text, limit).replace("\u2022", "")

    assert text_misfit("\u2022 Likes tea.") is None
    monkeypatch.setattr(card_fit, "clean_label", dropping_the_bullet)
    assert text_misfit("\u2022 Likes tea.") == "hidden"
    assert text_misfit("Likes tea.") is None


def test_the_line_separator_list_is_what_splitlines_splits_on() -> None:
    splitting = {
        chr(point) for point in range(sys.maxunicode + 1) if len(f"a{chr(point)}b".splitlines()) > 1
    }
    assert splitting == card_fit._LINE_SEPARATORS | {"\n", "\r"}  # pyright: ignore[reportPrivateUsage]
