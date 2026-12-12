"""Unit tests: the look diff context, round 6 (task 250).

Found by the PR #319 sixth re-check. A window's own toolbar or tab bar
holds only controls, so it counted as acting beside the labelled sections
next to it, and every change in a section widened to the whole view. The
bar no longer counts when it is the only toolbar or tab group in the window.

The ``test_known_limit_…`` tests pin shapes the rule does not cover yet:
item 0's Delete keeps its ref and is not printed when item 0's data
changes. They pass today by design and show today's exact result, so
task 396 (withdraw every ref the diff does not print inside a changed
list, table, outline, grid or scroll area) changes them on purpose.
"""

import pytest

from maxd.desktop.view import AxNode, Presentation, present
from unit.desktop.test_look import view_of

_ITEMS: int = 20
# Item i owns keys 1000 + 50 * i .. 1000 + 50 * i + 49; its Delete is base + 10.
_DELETE_OFFSET: int = 10


def _base(index: int) -> int:
    return 1000 + 50 * index


def _text(index: int, first: str) -> AxNode:
    return AxNode(
        role="AXStaticText",
        key=_base(index) + 1,
        value=first if index == 0 else f"Invoice {index}",
    )


def _delete(index: int) -> AxNode:
    return AxNode(role="AXButton", key=_base(index) + _DELETE_OFFSET, title="Delete")


def _look_twice(first: AxNode, second: AxNode) -> tuple[Presentation, str]:
    """The second look's presentation and item 0's Delete ref in it."""
    view, refs = view_of(first)
    shown_first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(second, refs)
    shown = present(changed, view, False, shown_first.issued, shown_first.expandable)
    delete_ref: str = next(
        f"a{node.ref}" for node in changed.nodes if node.key == _base(0) + _DELETE_OFFSET
    )
    return shown, delete_ref


def _assert_known_limit(shown: Presentation, delete_ref: str, lines: int) -> None:
    """Today's exact result: a diff of ``lines`` lines that keeps item 0's
    Delete issued and does not print it."""
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == lines, shown.text
    assert "Invoice 99" in shown.text
    assert delete_ref in shown.issued
    assert f"[{delete_ref}]" not in shown.text


def _preferences(toggled: bool) -> AxNode:
    tabs = tuple(
        AxNode(role="AXRadioButton", key=20 + tab, title=f"Tab {tab}", value=float(tab == 0))
        for tab in range(5)
    )

    def section(at: int) -> AxNode:
        boxes = tuple(
            AxNode(
                role="AXCheckBox",
                key=1000 + at * 100 + box + 1,
                title=f"Option {at}.{box}",
                value=1.0 if toggled and (at, box) == (0, 0) else 0.0,
            )
            for box in range(6)
        )
        explanation = AxNode(
            role="AXStaticText", key=1000 + at * 100 + 50, value=f"Explains section {at}"
        )
        return AxNode(
            role="AXGroup",
            key=1000 + at * 100,
            description=f"Section {at}",
            children=(explanation, *boxes),
        )

    return AxNode(
        role="AXWindow",
        key=1,
        title="Preferences",
        children=(
            AxNode(role="AXToolbar", key=2, children=tabs),
            *(section(at) for at in range(4)),
        ),
    )


def test_a_window_toolbar_does_not_widen_a_change_in_a_section() -> None:
    """Finding 3: the window's toolbar of tabs made every section change a
    full view (39 of 39 lines); the changed section prints alone."""
    view, refs = view_of(_preferences(False))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(_preferences(True), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert len(changed.nodes) == 39
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == 9, shown.text
    assert "Explains section 0" in shown.text
    assert "Option 0.5" in shown.text
    assert "Section 1" not in shown.text


def _labelled_actions(label: str) -> tuple[AxNode, AxNode]:
    def window(first: str) -> AxNode:
        items = tuple(
            AxNode(
                role="AXGroup",
                key=_base(index),
                children=(
                    _text(index, first),
                    AxNode(
                        role="AXGroup",
                        key=_base(index) + 11,
                        description="Actions",
                        children=(
                            AxNode(role="AXStaticText", key=_base(index) + 12, value=label),
                            _delete(index),
                        ),
                    ),
                ),
            )
            for index in range(_ITEMS)
        )
        body = AxNode(role="AXList", key=2, title="Items", children=items)
        return AxNode(role="AXWindow", key=1, title="Win", children=(body,))

    return window("Invoice 0"), window("Invoice 99")


@pytest.mark.parametrize("label", ["Actions:", "2", "⌘⌫"], ids=["label", "badge", "shortcut"])
def test_known_limit_a_control_wrapped_with_a_label_text(label: str) -> None:
    """A Delete wrapped together with a label, badge or shortcut text: the
    wrapper shows text, so it is not an acting sibling, and only the
    changed text prints. Task 396 will withdraw the Delete's ref."""
    shown, delete_ref = _look_twice(*_labelled_actions(label))
    _assert_known_limit(shown, delete_ref, 2)


def _two_row_records(role: str, first: str) -> AxNode:
    rows = tuple(
        row
        for index in range(_ITEMS)
        for row in (
            AxNode(
                role="AXRow",
                key=_base(index),
                children=(
                    AxNode(role="AXCell", key=_base(index) + 2, children=(_text(index, first),)),
                ),
            ),
            AxNode(
                role="AXRow",
                key=_base(index) + 20,
                children=(
                    AxNode(role="AXCell", key=_base(index) + 21, children=(_delete(index),)),
                ),
            ),
        )
    )
    return AxNode(
        role="AXWindow",
        key=1,
        title="Win",
        children=(AxNode(role=role, key=2, title="Items", children=rows),),
    )


@pytest.mark.parametrize("role", ["AXTable", "AXOutline"])
def test_known_limit_a_record_that_spans_two_rows(role: str) -> None:
    """A record whose data is one row and whose Delete is the next row: a
    row is a unit of its own, so the changed row prints without its
    record's second row. Task 396 will withdraw the Delete's ref."""
    shown, delete_ref = _look_twice(
        _two_row_records(role, "Invoice 0"), _two_row_records(role, "Invoice 99")
    )
    _assert_known_limit(shown, delete_ref, 4)


def _expanded_outline(first: str) -> AxNode:
    rows: list[AxNode] = []
    for index in range(_ITEMS):
        triangle = AxNode(
            role="AXDisclosureTriangle", key=_base(index) + 5, value=float(index == 0)
        )
        cell = AxNode(role="AXCell", key=_base(index) + 2, children=(_text(index, first),))
        rows.append(AxNode(role="AXRow", key=_base(index), children=(triangle, cell)))
    detail = AxNode(
        role="AXRow",
        key=_base(0) + 20,
        children=(AxNode(role="AXCell", key=_base(0) + 21, children=(_delete(0),)),),
    )
    rows.insert(1, detail)
    return AxNode(
        role="AXWindow",
        key=1,
        title="Win",
        children=(AxNode(role="AXOutline", key=2, title="Items", children=tuple(rows)),),
    )


def test_known_limit_an_expanded_outline_row_whose_detail_row_holds_the_control() -> None:
    """Row 0 is expanded and its detail row holds Delete: the changed row
    prints without the detail row. Task 396 will withdraw the Delete's ref."""
    shown, delete_ref = _look_twice(_expanded_outline("Invoice 0"), _expanded_outline("Invoice 99"))
    _assert_known_limit(shown, delete_ref, 5)


def _rename_in_place(first: str) -> AxNode:
    items = tuple(
        node
        for index in range(_ITEMS)
        for node in (
            AxNode(role="AXTextField", key=_base(index) + 1, value=first, focused=True)
            if index == 0
            else _text(index, first),
            _delete(index),
        )
    )
    body = AxNode(
        role="AXScrollArea", key=2, children=(AxNode(role="AXGroup", key=3, children=items),)
    )
    return AxNode(role="AXWindow", key=1, title="Win", children=(body,))


def test_known_limit_a_field_editing_one_item_of_a_text_list() -> None:
    """A focused field that is one item's editor in a pruned list whose
    other items are plain text: with no other text-entry sibling it is a
    composer to the rule, and prints alone. Task 396 will withdraw the
    Delete's ref."""
    shown, delete_ref = _look_twice(_rename_in_place("Invoice 0"), _rename_in_place("Invoice 99"))
    _assert_known_limit(shown, delete_ref, 2)
