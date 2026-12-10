"""Dropdown options and secret fields: folding, listing within a budget, matching, masking."""

from maxd.browser.snapshot import (
    Dropdown,
    DropdownOption,
    OptionEntry,
    SnapshotLine,
    closest_first,
    entries_of,
    filled_fields,
    find_lines,
    fold_options,
    has_option,
    hide_values,
    parse_snapshot,
    render_lines,
    render_options,
    viewport_filter,
)

# Written the way Playwright writes it: a collapsed <select> lists its options without a ref and
# without a size, a name with a colon quotes the whole line, and the flags of an option come in
# the order disabled, selected.
_SNAPSHOT: str = """\
- generic [active] [ref=e1] [box=8,8,1264,90]:
  - combobox "Odd" [ref=e3] [box=40,9,136,19]:
    - option "Say \\"hi\\"" [box=0,0,0,0]
    - 'option "Mr: Smith" [box=0,0,0,0]'
    - option "Pick one…" [disabled] [selected] [box=0,0,0,0]
    - option "[selected] trick" [box=0,0,0,0]
    - option [box=0,0,0,0]
  - listbox "Toppings" [ref=e8] [box=40,40,100,40]:
    - option "Cheese" [ref=e9] [box=40,40,100,20]
    - option "Ham" [selected] [ref=e10] [box=40,60,100,20]
  - button "Go" [ref=e4] [box=180,8,34,21]
"""

# What Chrome's AI snapshot prints for a page of filled fields: a field without a placeholder
# shows its value on its line, one with a placeholder on a "text" line under it, quoted when it
# is a number.
_GOLDEN: str = """- generic [active] [ref=e1]:
  - generic [ref=e2]:
    - text: Pass
    - textbox "Pass" [ref=e3]: hunter2
  - generic [ref=e4]:
    - text: Code
    - textbox "Code" [ref=e5]:
      - /placeholder: 6 digits
      - text: "123456"
  - generic [ref=e6]:
    - text: Name
    - textbox "Name" [ref=e9]:
      - /placeholder: Your name
      - text: Ada
  - textbox "Plain" [ref=e11]: Grace
  - searchbox "Find" [ref=e13]: apples
  - textbox "Empty" [ref=e14]
  - link "Pass the test" [ref=e15]
  - button "Send" [ref=e16]
"""
_SECRET_REFS: frozenset[str] = frozenset({"e3", "e5"})

# A card's expiry in dropdowns, as Chrome's snapshot lists a collapsed one: its options without
# refs, the chosen one marked.
_DROPDOWNS: str = """- generic [active] [ref=e1]:
  - combobox "Expiry month" [ref=e2]:
    - option "01" [box=0,0,0,0]
    - option "02" [selected] [box=0,0,0,0]
  - combobox "Country" [ref=e3]:
    - option "Norway" [selected] [box=0,0,0,0]
    - option "Sweden" [box=0,0,0,0]
  - combobox "Empty" [ref=e4]:
    - option "None" [box=0,0,0,0]
"""


def _option(label: str, value: str, selected: bool) -> DropdownOption:
    return DropdownOption(label=label, value=value, selected=selected, disabled=False)


def test_the_options_of_a_collapsed_dropdown_move_onto_its_line() -> None:
    folded: tuple[SnapshotLine, ...] = fold_options(parse_snapshot(_SNAPSHOT))
    view: str = render_lines(viewport_filter(folded, 1280, 860, 0))
    assert view.splitlines() == [
        '- combobox "Odd" [ref=e3]: options "Say \\"hi\\"", "Mr: Smith", '
        '"Pick one…" [selected] [disabled], "[selected] trick", ""',
        '- listbox "Toppings" [ref=e8]:',
        '  - option "Cheese" [ref=e9]',
        '  - option "Ham" [selected] [ref=e10]',
        '- button "Go" [ref=e4]',
    ]


def test_a_choice_that_does_not_fit_is_named_after_the_count() -> None:
    entries: list[OptionEntry] = [
        OptionEntry(name=f'"Number {n}"', selected=n == 250, disabled=False) for n in range(300)
    ]
    listed: str = render_options(entries, 100)
    assert listed.startswith('options "Number 0", "Number 1", "Number 2"')
    assert listed.endswith(', … and 292 more (selected: "Number 250")')
    assert render_options(entries[:3], 100) == 'options "Number 0", "Number 1", "Number 2"'
    assert render_options([], 100) == "no options"


def test_options_are_matched_like_playwright_and_the_closest_come_first() -> None:
    dropdown: Dropdown = Dropdown(
        options=(
            _option("Standard (3-5 days)", "std", True),
            _option("Express  (next\u200b day)", "exp", False),
        )
    )
    assert has_option(dropdown, "std")
    assert has_option(dropdown, "Express (next day)")
    assert not has_option(dropdown, "express (next day)")
    assert [found.value for found in closest_first(dropdown.options, "next day delivery")] == [
        "exp",
        "std",
    ]
    entries: tuple[OptionEntry, ...] = entries_of((_option("", "x", False), dropdown.options[1]))
    assert [entry.name for entry in entries] == ['"x"', '"Express (next day)"']


def test_the_fields_that_show_a_value_are_found_on_their_line_and_under_it() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(_GOLDEN)
    assert [line.ref for line in filled_fields(lines)] == ["e3", "e5", "e9", "e11", "e13"]


def test_a_marked_fields_value_is_hidden_and_the_rest_stays() -> None:
    hidden: tuple[SnapshotLine, ...] = hide_values(parse_snapshot(_GOLDEN), _SECRET_REFS)
    view: str = render_lines(hidden)
    for value in ("hunter2", "123456"):
        assert value not in view, value
    assert 'textbox "Pass" [ref=e3]: [hidden]' in view
    assert "- text: [hidden]" in view and "- /placeholder: 6 digits" in view
    for kept in ("Ada", "Grace", "apples", 'link "Pass the test" [ref=e15]'):
        assert kept in view, kept
    # A search finds the field by its name, never by its value.
    assert find_lines(hidden, "hunter2", 10) == ()
    assert any("[hidden]" in hit for hit in find_lines(hidden, "Pass", 10))


def test_the_choice_of_a_dropdown_the_page_marks_secret_is_hidden() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(_DROPDOWNS)
    assert [line.ref for line in filled_fields(lines)] == ["e2", "e3"]
    view: str = render_lines(fold_options(hide_values(lines, frozenset({"e2"}))))
    assert 'combobox "Expiry month" [ref=e2]: options "01", "02"' in view
    assert '"02" [selected]' not in view
    assert 'combobox "Country" [ref=e3]: options "Norway" [selected], "Sweden"' in view
    assert find_lines(hide_values(lines, frozenset({"e2"})), "selected", 10) == ()


def test_a_ref_written_into_a_name_and_a_quoted_key_are_not_mistaken() -> None:
    tricky: str = (
        '- textbox "Note [ref=e3]" [ref=e9]: kept\n- \'textbox "Login: user" [ref=e3]\': hunter2\n'
    )
    hidden: str = render_lines(hide_values(parse_snapshot(tricky), frozenset({"e3"})))
    assert "kept" in hidden and "hunter2" not in hidden
