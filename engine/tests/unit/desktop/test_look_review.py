"""Presenting a look, the #319 review fixes: skeleton coverage, row diffs,
unclipped change detection, density by size, diff after a skeleton."""

from dataclasses import replace

from maxd.desktop.view import AxNode, Presentation, expand_presentation, present
from unit.desktop.test_look import dense, mail_window, region_ref, view_of


def compose_window(top_buttons: int) -> AxNode:
    """A dense compose window: top-level controls, a toolbar, a table, an outline."""
    toolbar = AxNode(
        role="AXToolbar",
        key=504,
        children=tuple(
            AxNode(role="AXButton", key=700 + index, title=name)
            for index, name in enumerate(("Attach", "Format", "Discard"))
        ),
    )
    rows = tuple(
        AxNode(
            role="AXRow",
            key=1000 + index * 10,
            children=(
                AxNode(
                    role="AXCell",
                    key=1001 + index * 10,
                    children=(
                        AxNode(
                            role="AXStaticText",
                            key=1002 + index * 10,
                            value=f"Subject of message number {index} in the list",
                        ),
                    ),
                ),
            ),
        )
        for index in range(110)
    )
    outline = AxNode(
        role="AXOutline",
        key=501,
        title="Folders",
        children=tuple(
            AxNode(
                role="AXRow",
                key=600 + index * 2,
                children=(AxNode(role="AXStaticText", key=601 + index * 2, value=f"F{index}"),),
            )
            for index in range(5)
        ),
    )
    return AxNode(
        role="AXWindow",
        key=514,
        title="Compose",
        children=(
            AxNode(role="AXButton", key=10, title="Send"),
            AxNode(role="AXTextField", key=11, title="To", value="a@b.c", focused=True),
            *(
                AxNode(
                    role="AXButton",
                    key=100 + index,
                    title=f"Top level action number {index} with a long name",
                )
                for index in range(top_buttons)
            ),
            toolbar,
            AxNode(role="AXTable", key=513, title="Messages", children=rows),
            outline,
        ),
    )


def test_a_skeleton_shows_controls_no_region_covers() -> None:
    """#319 review: the top-level Send button and the focused To field sat
    outside every region, so the skeleton hid them and expanding the window
    returned the same skeleton."""
    view, _refs = view_of(compose_window(0))
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"
    assert '"Send"' in shown.text
    assert '"To"' in shown.text and "focused" in shown.text
    assert region_ref(shown, "Send") in shown.issued
    assert region_ref(shown, "To") in shown.issued
    # The root is never expandable; a real region still is.
    root_ref: str = region_ref(shown, "Compose")
    assert root_ref not in shown.expandable
    assert expand_presentation(view, root_ref, shown.issued, shown.expandable) is None
    expanded = expand_presentation(
        view, region_ref(shown, "Folders"), shown.issued, shown.expandable
    )
    assert expanded is not None and '"F0"' in expanded.text


def test_a_skeleton_that_cannot_show_uncovered_controls_falls_back_to_full() -> None:
    """#319 review: when the uncovered controls do not fit beside the regions,
    the fitted full view wins instead of hiding them."""
    view, _refs = view_of(compose_window(200))
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "full"
    assert '"Send"' in shown.text
    assert '"To"' in shown.text
    assert len(shown.text) <= 8500


def invoice_window(texts: tuple[str, ...]) -> AxNode:
    rows = tuple(
        AxNode(
            role="AXRow",
            key=1000 + index * 10,
            children=(
                AxNode(role="AXStaticText", key=1001 + index * 10, value=text),
                AxNode(role="AXButton", key=1002 + index * 10, title="Delete"),
            ),
        )
        for index, text in enumerate(texts)
    )
    return AxNode(
        role="AXWindow",
        key=1,
        title="Invoices",
        children=(AxNode(role="AXTable", key=2, title="Invoices", children=rows),),
    )


def delete_refs(text: str) -> list[str]:
    return [line.split("]")[0].strip(" [") for line in text.splitlines() if '"Delete"' in line]


def test_a_diff_prints_the_whole_row_a_changed_line_sits_in() -> None:
    """#319 review: reused table rows showed new data while their Delete
    buttons kept refs issued beside the old data, unseen in the diff."""
    texts = tuple(f"Invoice {index}" for index in range(20))
    view, refs = view_of(invoice_window(texts))
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    assert first.kind == "full"
    moved = ("Invoice 3", "Invoice 4", "Invoice 5", *texts[3:])
    changed, _refs = view_of(invoice_window(moved), refs)
    shown: Presentation = present(
        changed, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "diff"
    deletes: list[str] = delete_refs(first.text)
    # The changed rows print whole: each Delete is shown beside its new data.
    for ref in deletes[:3]:
        assert f"[{ref}]" in shown.text
        assert ref in shown.issued
    assert '"Invoice 3"' in shown.text
    # An untouched row's Delete is withheld inside the changed table.
    assert deletes[10] not in shown.issued
    assert deletes[10] in shown.withdrawn
    assert f"[{deletes[10]}]" not in shown.text


def test_a_diff_prints_a_row_a_line_was_removed_from() -> None:
    """#319 review: a line gone from a row changes what its controls act on."""
    texts = tuple(f"Invoice {index}" for index in range(20))
    view, refs = view_of(invoice_window(texts))
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    root = invoice_window(texts)
    table = root.children[0]
    rows = (
        replace(table.children[0], children=table.children[0].children[1:]),
        *table.children[1:],
    )
    changed, _refs = view_of(replace(root, children=(replace(table, children=rows),)), refs)
    shown: Presentation = present(
        changed, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "diff"
    assert "1 gone" in shown.text
    assert f"[{delete_refs(first.text)[0]}]" in shown.text


def test_a_change_beyond_the_clipped_value_is_a_change() -> None:
    """#319 review: typing at the end of a long text area compared equal on
    the clipped line and the diff claimed no change."""

    def window(value: str) -> AxNode:
        return AxNode(
            role="AXWindow",
            key=1,
            title="Note",
            children=(
                AxNode(role="AXTextArea", key=2, title="Body", value=value, focused=True),
                *(
                    AxNode(role="AXButton", key=100 + index, title=f"B{index}")
                    for index in range(20)
                ),
            ),
        )

    view, refs = view_of(window("x" * 200))
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(window("x" * 199 + "y"), refs)
    shown: Presentation = present(
        changed, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "diff"
    assert "no change" not in shown.text
    assert "value changed: now 200 chars" in shown.text
    assert 'ends "...' in shown.text and 'y")' in shown.text


def test_many_short_controls_that_fit_are_presented_in_full() -> None:
    """#319 review: 261 short checkboxes fit the budget yet got a skeleton
    on node count alone; density is the fitted view omitting lines."""
    groups = tuple(
        AxNode(
            role="AXGroup",
            key=1000 + group * 1000,
            title=f"Group {group}",
            children=tuple(
                AxNode(
                    role="AXCheckBox",
                    key=1001 + group * 1000 + index,
                    title=str(group * 87 + index),
                    value=0.0,
                )
                for index in range(87)
            ),
        )
        for group in range(3)
    )
    root = AxNode(role="AXWindow", key=1, title="Options", children=groups)
    view, _refs = view_of(root)
    assert len(view.nodes) == 265
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "full"
    assert shown.text.count("checkbox") == 261


def test_a_window_of_long_lines_under_the_old_threshold_is_dense() -> None:
    """#319 review: density by size, not node count, in the other direction
    too: fewer, longer lines that the fitted view would omit."""
    rows = tuple(
        AxNode(
            role="AXRow",
            key=1000 + index * 10,
            children=(
                AxNode(
                    role="AXCell",
                    key=1001 + index * 10,
                    children=(
                        AxNode(
                            role="AXStaticText",
                            key=1002 + index * 10,
                            value=f"Subject {index} " + "x" * 180,
                        ),
                    ),
                ),
            ),
        )
        for index in range(60)
    )
    root = AxNode(
        role="AXWindow",
        key=1,
        title="Mail",
        children=(AxNode(role="AXTable", key=2, title="Messages", children=rows),),
    )
    view, _refs = view_of(root)
    assert len(view.nodes) < 250
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"


def test_a_diff_after_a_skeleton_says_where_the_change_sits() -> None:
    """#319 review: a diff after a skeleton counted lines the model never saw
    as plain unchanged and did not say which region a changed line sits in."""
    view, refs = dense()
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    assert first.kind == "skeleton"
    changed_root: AxNode = mail_window(120)
    sidebar = changed_root.children[1].children[0]
    rows = list(sidebar.children)
    rows[0] = replace(rows[0], children=(replace(rows[0].children[0], value="Inbox (3)"),))
    changed_root = replace(
        changed_root,
        children=(
            changed_root.children[0],
            replace(
                changed_root.children[1],
                children=(
                    replace(sidebar, children=tuple(rows)),
                    changed_root.children[1].children[1],
                ),
            ),
        ),
    )
    changed, _refs = view_of(changed_root, refs)
    shown: Presentation = present(
        changed, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "diff"
    assert "unchanged elsewhere in the window" in shown.text
    assert '"Inbox (3)"' in shown.text
    assert 'outline "Mailboxes")' in shown.text
