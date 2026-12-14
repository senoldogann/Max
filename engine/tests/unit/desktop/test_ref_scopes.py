"""Task 396: raw-container boundaries, scope changes, and cost fixtures."""

from dataclasses import replace

from maxd.desktop.view import AxNode, ViewLimits, build_view, present
from maxd.desktop.view.look import Presentation
from maxd.desktop.view.scopes import can_carry, changed_scopes
from unit.desktop.test_look import view_of


def _comparison(before: AxNode, after: AxNode) -> tuple[Presentation, Presentation]:
    first_view, refs = view_of(before)
    first = present(first_view, None, False, frozenset(), frozenset())
    last_view, _ = view_of(after, refs)
    return first, present(last_view, first_view, False, first.issued, first.expandable)


def _ref(text: str, label: str) -> str:
    line = next(line for line in text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


def settings_window(enabled: tuple[int, ...]) -> AxNode:
    """Reproduced from #319's settings description, not its original probe."""
    sections = tuple(
        AxNode(
            "AXGroup",
            100 + section * 100,
            title=f"Section {section}",
            children=(
                AxNode("AXStaticText", 101 + section * 100, value=f"About section {section}"),
                *(
                    AxNode(
                        "AXCheckBox",
                        102 + section * 100 + toggle,
                        title=f"Option {section}.{toggle}",
                        value=float(section == 0 and toggle in enabled),
                    )
                    for toggle in range(10)
                ),
            ),
        )
        for section in range(6)
    )
    pane = AxNode("AXScrollArea", 2, children=sections)
    return AxNode("AXWindow", 1, title="Settings", children=(pane,))


def finder_window(first: str) -> AxNode:
    """Reproduced from #319's Finder description: sidebar beside a file table."""
    locations = tuple(
        AxNode("AXRow", 10 + index * 2, children=(AxNode("AXButton", 11 + index * 2, title=label),))
        for index, label in enumerate(("Home", "Projects", "Downloads"))
    )
    rows = tuple(
        AxNode(
            "AXRow",
            100 + 10 * index,
            children=(
                AxNode(
                    "AXCell",
                    101 + 10 * index,
                    children=(
                        AxNode(
                            "AXStaticText",
                            102 + 10 * index,
                            value=first if index == 0 else f"File {index}",
                        ),
                    ),
                ),
                AxNode(
                    "AXCell",
                    103 + 10 * index,
                    children=(AxNode("AXButton", 104 + 10 * index, title=f"Open {index}"),),
                ),
            ),
        )
        for index in range(29)
    )
    sidebar = AxNode("AXOutline", 2, title="Places", children=locations)
    table = AxNode("AXTable", 3, title="Files", children=rows)
    return AxNode("AXWindow", 1, title="Finder", children=(sidebar, table))


def test_settings_toggles_preserve_small_diffs_and_print_the_next_target() -> None:
    """Task 396: three toggles in one Settings section need no extra looks."""
    for before, after in (((), (0,)), ((0,), (0, 1)), ((0, 1), (0, 1, 2))):
        first, diff = _comparison(settings_window(before), settings_window(after))
        assert diff.kind == "diff"
        assert len(diff.text.splitlines()) == 13
        next_ref = _ref(first.text, "Option 0.3")
        assert next_ref in diff.issued and f"[{next_ref}]" in diff.text
        other_section = _ref(first.text, "Option 5.3")
        assert other_section not in diff.issued


def test_finder_table_change_does_not_withdraw_sidebar_shortcuts() -> None:
    """Task 396: separate Finder scopes do not force a look before a sidebar action."""
    first, diff = _comparison(finder_window("File 0"), finder_window("Renamed"))
    assert diff.kind == "diff" and len(diff.text.splitlines()) == 6
    sidebar = _ref(first.text, "Downloads")
    assert sidebar in diff.issued and f"[{sidebar}]" not in diff.text
    assert _ref(first.text, "Open 28") not in diff.issued


def _nested(value: str) -> AxNode:
    text = AxNode("AXStaticText", 12, value=value)
    inner = AxNode("AXList", 11, children=(text,))
    outer_button = AxNode("AXButton", 13, title="Outer")
    clean = AxNode("AXList", 14, children=(AxNode("AXButton", 15, title="Separate"),))
    outer = AxNode("AXBrowser", 10, children=(inner, outer_button, clean))
    return AxNode("AXWindow", 1, children=(outer,))


def test_nested_edit_dirties_ancestors_but_not_sibling_scopes() -> None:
    """Task 396: a dirty inner list invalidates carried refs in its outer item."""
    before, refs = view_of(_nested("Old"))
    after, _ = view_of(_nested("New"), refs)
    dirty = changed_scopes(before.scopes, after.scopes)
    assert dirty.own == {11}
    assert dirty.with_ancestors == {10, 11}
    assert not can_carry(refs.by_key[13], before.scopes, after.scopes, dirty)
    assert can_carry(refs.by_key[15], before.scopes, after.scopes, dirty)


def test_scope_does_not_fingerprint_secure_text_or_carry_an_incomplete_scope() -> None:
    """Task 396: private text is excluded and unobserved descendants never carry refs."""
    secret = AxNode("AXTextField", 3, subrole="AXSecureTextField", value="Secure fixture A")
    scope = AxNode("AXList", 2, children=(secret,))
    before, refs = view_of(scope)
    after, _ = view_of(replace(scope, children=(replace(secret, value="Secure fixture B"),)), refs)
    assert before.scopes == after.scopes
    cut, _ = build_view(scope, replace(ViewLimits(), max_depth=0), refs)
    incomplete = changed_scopes(cut.scopes, cut.scopes)
    assert incomplete.own == incomplete.with_ancestors == {2}
    assert not can_carry(refs.by_key[2], cut.scopes, cut.scopes, incomplete)


def test_equal_length_long_text_edit_changes_its_scope() -> None:
    """Task 396: a changed long value cannot carry refs on its length alone."""
    content = AxNode("AXStaticText", 2, value="X" * 4001)
    scope = AxNode("AXList", 1, children=(content, AxNode("AXButton", 3, title="Action")))
    before, refs = view_of(scope)
    after, _ = view_of(
        replace(scope, children=(replace(content, value="Y" * 4001), scope.children[1])), refs
    )
    dirty = changed_scopes(before.scopes, after.scopes)
    assert dirty.own == dirty.with_ancestors == {1}
    assert not can_carry(refs.by_key[3], before.scopes, after.scopes, dirty)


def test_pruned_wrapper_change_is_not_an_unchanged_look() -> None:
    """Task 396: raw reparenting can change scope data with identical printed nodes."""
    before = finder_window("File 0")
    sidebar, table = before.children
    # An unlabelled scroll wraps the table's first row without printing a line.
    wrapped = AxNode("AXScrollArea", 999, children=table.children[:1])
    after = replace(
        before, children=(sidebar, replace(table, children=(wrapped, *table.children[1:])))
    )
    initial, diff = _comparison(before, after)
    assert diff.kind == "diff" and diff.has_changes
    assert len(diff.text.splitlines()) == 1
    assert _ref(initial.text, "Open 0") not in diff.issued
    assert _ref(initial.text, "Open 28") not in diff.issued
    assert _ref(initial.text, "Downloads") in diff.issued


def test_withdrawal_count_never_pushes_a_fitting_diff_over_budget() -> None:
    """Task 396: preserve the fitted diff when the new count clause does not fit."""
    old, refs = view_of(finder_window("File 0"))
    first = present(old, None, False, frozenset(), frozenset())
    new, _ = view_of(finder_window("Renamed"), refs)
    roomy = present(new, old, False, first.issued, first.expandable)
    suffix = f"; {len(roomy.withdrawn)} refs withdrawn"
    assert suffix in roomy.marker
    tight = replace(new, limits=replace(new.limits, max_chars=len(roomy.text) - len(suffix) + 1))
    shown = present(tight, old, False, first.issued, first.expandable)
    assert shown.kind == "diff"
    assert shown.text == roomy.text.replace(suffix, "")
    assert shown.issued == roomy.issued
    assert shown.withdrawn == roomy.withdrawn
