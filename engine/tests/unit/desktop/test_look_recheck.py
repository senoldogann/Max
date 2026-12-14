"""Presenting a look, the task 250 re-check fixes (t3 message 1694):
unlabelled list items, the focused node, region notes, untitled windows."""

from dataclasses import replace

from maxd.desktop.view import AxNode, Presentation, expand_presentation, present
from unit.desktop.test_look import dense, mail_window, region_ref, view_of
from unit.desktop.test_look_review import delete_refs


def test_a_diff_of_unlabelled_list_items_prints_the_delete_beside_its_new_data() -> None:
    """Task 250 re-check N1: list items are unlabelled AXGroups, which emit
    no line, so a changed item text had no row/cell/group context and its
    Delete ref was carried over unseen beside the new data."""

    def window(texts: tuple[str, ...]) -> AxNode:
        items = tuple(
            AxNode(
                role="AXGroup",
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
            children=(AxNode(role="AXList", key=2, title="Invoices", children=items),),
        )

    texts = tuple(f"Invoice {index}" for index in range(20))
    view, refs = view_of(window(texts))
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    assert first.kind == "full"
    moved = (*texts[3:6], *texts[3:])
    changed, _refs = view_of(window(moved), refs)
    shown: Presentation = present(
        changed, view, first.skeleton_presented, first.issued, first.expandable
    )
    first_delete: str = delete_refs(first.text)[0]
    assert '"Invoice 3"' in shown.text
    # The first Delete is printed beside its new data, or not actable at all.
    assert f"[{first_delete}]" in shown.text or first_delete not in shown.issued


def test_a_skeleton_shows_the_focused_node_inside_a_region() -> None:
    """Task 250 re-check N4: a focused node inside a skeleton region was
    hidden, though it is where typing would go."""
    root = mail_window(120)
    toolbar = root.children[0]
    buttons = tuple(replace(button, focused=button.title == "Reply") for button in toolbar.children)
    root = replace(root, children=(replace(toolbar, children=buttons), root.children[1]))
    view, _refs = view_of(root)
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"
    assert '"Reply"' in shown.text and "focused" in shown.text
    assert region_ref(shown, "Reply") in shown.issued
    assert '"Get Mail"' not in shown.text


def _mail_with_status(status: str) -> AxNode:
    root = mail_window(120)
    sidebar = root.children[1].children[0]
    rows = (
        replace(
            sidebar.children[0], children=(replace(sidebar.children[0].children[0], value=status),)
        ),
        *sidebar.children[1:],
    )
    return replace(
        root,
        children=(
            root.children[0],
            replace(
                root.children[1],
                children=(replace(sidebar, children=rows), root.children[1].children[1]),
            ),
        ),
    )


def test_diff_region_notes_survive_a_second_diff_and_an_expansion() -> None:
    """Task 250 re-check N5: the region note and "elsewhere in the window"
    appeared only on the first diff after a skeleton, because the base kind
    became diff (and likewise after an expansion)."""
    view, refs = dense()
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    assert first.kind == "skeleton"
    expanded = expand_presentation(
        view, region_ref(first, "Mailboxes"), first.issued, first.expandable
    )
    assert expanded is not None
    changed, refs = view_of(_mail_with_status("Inbox (3)"), refs)
    shown: Presentation = present(
        changed, view, expanded.skeleton_presented, expanded.issued, expanded.expandable
    )
    assert shown.kind == "diff"
    assert "unchanged elsewhere in the window" in shown.text
    assert 'outline "Mailboxes")' in shown.text
    again, _refs = view_of(_mail_with_status("Inbox (4)"), refs)
    second: Presentation = present(
        again, changed, shown.skeleton_presented, shown.issued, shown.expandable
    )
    assert second.kind == "diff"
    assert "unchanged elsewhere in the window" in second.text
    assert 'outline "Mailboxes")' in second.text


def test_an_untitled_windows_first_region_is_expandable() -> None:
    """Task 250 re-check N8: an untitled window emits no line, so the first
    skeleton region (the toolbar) was taken as the root and could never be
    expanded, while its buttons leaked into the skeleton."""
    view, _refs = view_of(replace(mail_window(120), title=""))
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"
    toolbar_line: str = next(line for line in shown.text.splitlines() if "] toolbar" in line)
    toolbar_ref: str = toolbar_line.split("]")[0].strip(" [")
    assert toolbar_ref in shown.expandable
    assert '"Get Mail"' not in shown.text
    expanded = expand_presentation(view, toolbar_ref, shown.issued, shown.expandable)
    assert expanded is not None and '"Get Mail"' in expanded.text
