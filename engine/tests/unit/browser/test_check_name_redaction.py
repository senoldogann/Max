"""A filled secret in the name of what covers a human check is redacted before the name is cut.

Found in the fourth review of PR #565 (task 639): the page script cut the
covering element's text at 30 characters and ``_covered_by`` cut the name at
60, both before the run's redaction, so a filled value across either cut no
longer matched whole and its start reached the model in the check's note.
"""

from maxd.browser.driver.check_logic import NAME_CHARS, covering_name
from maxd.browser.driver.check_probe import UNDER_SCRIPT
from maxd.vault.redaction import CLIP_MARK, redact_text

_SECRET = "4929123456781234"


def _shown(raw: str) -> str:
    return redact_text(covering_name(raw), (_SECRET,))


def test_a_value_the_page_script_cut_leaves_no_part_of_itself() -> None:
    raw = "div " + "a" * 24 + _SECRET[:6] + "\0"  # the script kept 30 characters of text
    shown = _shown(raw)
    assert _SECRET[:4] not in shown
    assert shown.endswith(CLIP_MARK)
    assert "\0" not in shown


def test_a_value_across_the_name_cut_leaves_no_part_of_itself() -> None:
    raw = "div#" + "b" * (NAME_CHARS - 10) + _SECRET + " text"
    shown = _shown(raw)
    assert _SECRET[:4] not in shown
    assert shown.endswith(CLIP_MARK)


def test_a_short_name_is_kept_whole_and_a_whole_value_is_redacted() -> None:
    assert _shown("button#ok Accept") == "button#ok Accept"
    assert _shown(f"span {_SECRET}") == "span [redacted]"
    assert covering_name("") == "an unknown element"


def test_the_page_script_marks_the_text_it_cuts() -> None:
    assert "'\\u0000'" in UNDER_SCRIPT
