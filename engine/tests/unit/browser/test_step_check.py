"""Unit tests: the step check a click, type or select reports (task 327)."""

from maxd.browser.view.verify import (
    MAX_CHANGED_LINES,
    MAX_CHECK_CHARS,
    page_state,
    render_verification,
    text_delta,
    wants_check,
)

_BEFORE = """# viewport 1280x800, scroll 0,0
# document title: Form
- textbox "Email" [ref=e3]
- button "Save" [ref=e4]
- paragraph [ref=e5]: Unsaved"""

_AFTER = """# viewport 1280x800, scroll 0,0
# document title: Done
- textbox "Email" [ref=e3]: a@b.c
- button "Save" [active] [ref=e4]
- paragraph [ref=e5]: Saved"""


def test_a_view_body_gives_its_title_focus_and_lines() -> None:
    state = page_state("https://a.test/", _AFTER)
    assert state.title == "Done"
    assert state.focused == 'button "Save" [ref=e4]'
    assert state.lines == ('textbox "Email": a@b.c', 'button "Save"', "paragraph: Saved")


def test_focus_names_the_element_and_never_its_value() -> None:
    body = '# document title: Login\n- textbox "Password" [active] [ref=e9]: hunter2'
    assert page_state("https://a.test/", body).focused == 'textbox "Password" [ref=e9]'


def test_the_check_reports_title_focus_and_text_changes() -> None:
    before = page_state("https://a.test/", _BEFORE)
    after = page_state("https://a.test/", _AFTER)
    check = render_verification(before, after).split("\n")
    assert check[1] == "url unchanged: https://a.test/"
    assert check[2] == "title changed: Form -> Done"
    assert check[3] == 'focus changed: none -> button "Save" [ref=e4]'
    assert check[4] == "visible text: +2 -2 lines"
    assert "+ paragraph: Saved" in check
    assert "- paragraph: Unsaved" in check


def test_a_step_that_changed_nothing_says_so_yet() -> None:
    """The settle window may have ended before the page reacted (task 327): the check says
    "yet" and tells the model to look again before submitting again, so a delayed
    navigation does not read as a finished submit."""
    state = page_state("https://a.test/", _BEFORE)
    check = render_verification(state, state)
    assert "visible text: no change yet" in check
    assert "look again before submitting again" in check
    assert "focus: none" in check


def test_the_check_stays_within_its_named_size_bound() -> None:
    """The step check sits in front of the view, so it never grows past its bound (task 327)."""
    before = page_state("u", "- list [ref=e1]")
    after = page_state(
        "u",
        "\n".join(f'- listitem "row {i} {"x" * 300}" [ref=e{i}]' for i in range(30)),
    )
    check = render_verification(before, after)
    assert len(check) <= MAX_CHECK_CHARS


def test_a_new_page_does_not_repeat_its_lines() -> None:
    before = page_state("https://a.test/", _BEFORE)
    after = page_state("https://a.test/next", _AFTER)
    check = render_verification(before, after)
    assert "url changed: https://a.test/ -> https://a.test/next" in check
    assert "a new page" in check
    assert "+ " not in check


def test_the_text_diff_is_capped() -> None:
    before = page_state("u", "- list [ref=e1]")
    after = page_state("u", "\n".join(f"- listitem [ref=e{i}]: row {i}" for i in range(30)))
    lines = render_verification(before, after).split("\n")
    added = [line for line in lines if line.startswith("+ ")]
    assert len(added) == MAX_CHANGED_LINES + 1
    assert added[-1] == f"+ … {30 - MAX_CHANGED_LINES} more"
    long = page_state("u", f'- heading "{"x" * 500}" [ref=e1]')
    assert max(len(line) for line in render_verification(before, long).split("\n")) < 200


def test_without_an_earlier_view_the_check_states_where_the_page_is() -> None:
    check = render_verification(None, page_state("https://a.test/", _AFTER))
    assert "no earlier view" in check and "title: Done" in check


def test_only_clicks_types_and_selects_are_checked() -> None:
    assert wants_check(["scroll", "click"])
    assert wants_check(["select"]) and wants_check(["type"])
    assert not wants_check(["scroll", "press", "wait_for"])


def test_the_text_delta_is_a_multiset_diff() -> None:
    added, removed = text_delta(["a", "b", "b"], ["b", "c", "b", "b"])
    assert added == ["c", "b"]
    assert removed == ["a"]
