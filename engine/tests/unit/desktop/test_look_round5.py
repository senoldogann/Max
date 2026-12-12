"""Unit tests: the look diff context, round 5 (task 250).

Found by the PR #319 fourth re-check. A focused checkbox was its own
context like a focused text field, so a re-sorted to-do list printed the
checkbox alone and kept its Delete actable unshown. And the sibling rule
tested only the candidate's own siblings, so a Delete beside the
candidate's parent or grandparent (an order card's table of lines, a
nested list, a labelled wrapper) stayed outside the printed context. The
exception is now for text-entry roles only, and a candidate is accepted
only when neither it nor any ancestor below the outermost enclosing
container has a control among its siblings.
"""

import pytest

from maxd.desktop.view import AxNode, present
from unit.desktop.test_look import view_of


def _shown_beside_delete(first: AxNode, second: AxNode, changed_text: str) -> None:
    """Present twice; item 0's Delete must never stay actable unshown
    beside the changed data it acts on."""
    view, refs = view_of(first)
    shown_first = present(view, None, False, frozenset(), frozenset())
    delete_ref = next(
        f"a{node.ref}" for node in view.nodes if node.role == "AXButton" and node.label == "Delete"
    )
    assert delete_ref in shown_first.issued

    changed, _refs = view_of(second, refs)
    shown = present(changed, view, False, shown_first.issued, shown_first.expandable)

    assert not (
        shown.kind == "diff" and delete_ref in shown.issued and f"[{delete_ref}]" not in shown.text
    )
    assert changed_text in shown.text
    assert f"[{delete_ref}]" in shown.text


def _todo_window(first: str) -> AxNode:
    items = tuple(
        AxNode(
            role="AXGroup",
            key=100 + index * 10,
            children=(
                AxNode(
                    role="AXCheckBox",
                    key=101 + index * 10,
                    title=first if index == 0 else f"Invoice {index}",
                    value=0.0,
                    focused=index == 0,
                ),
                AxNode(role="AXButton", key=102 + index * 10, title="Delete"),
            ),
        )
        for index in range(20)
    )
    body = AxNode(
        role="AXScrollArea", key=2, children=(AxNode(role="AXGroup", key=3, children=items),)
    )
    return AxNode(role="AXWindow", key=1, title="Todo", children=(body,))


def test_a_focused_checkbox_never_keeps_the_delete_beside_it_unshown() -> None:
    """Round 5 item 1: the focused exception printed the re-sorted
    checkbox alone; only a focused text-entry control is its own
    context."""
    _shown_beside_delete(_todo_window("Invoice 0"), _todo_window("Invoice 99"), "Invoice 99")


def _nested_data(shape: str, index: int, first: str) -> AxNode:
    text = AxNode(
        role="AXStaticText",
        key=101 + index * 10,
        value=first if index == 0 else f"Invoice {index}",
    )
    if shape == "table":
        cell = AxNode(role="AXCell", key=105 + index * 10, children=(text,))
        row = AxNode(role="AXRow", key=104 + index * 10, children=(cell,))
        return AxNode(role="AXTable", key=103 + index * 10, title="Lines", children=(row,))
    if shape == "list":
        return AxNode(role="AXList", key=103 + index * 10, title="Tags", children=(text,))
    body = AxNode(role="AXGroup", key=104 + index * 10, description="Body", children=(text,))
    return AxNode(
        role="AXScrollArea", key=103 + index * 10, description="Preview", children=(body,)
    )


def _nested_window(shape: str, first: str) -> AxNode:
    items = tuple(
        AxNode(
            role="AXGroup",
            key=100 + index * 10,
            children=(
                _nested_data(shape, index, first),
                AxNode(role="AXButton", key=102 + index * 10, title="Delete"),
            ),
        )
        for index in range(20)
    )
    if shape == "scroll":
        body = AxNode(
            role="AXScrollArea", key=2, children=(AxNode(role="AXGroup", key=3, children=items),)
        )
    else:
        body = AxNode(role="AXList", key=2, title="Orders", children=items)
    return AxNode(role="AXWindow", key=1, title="Orders", children=(body,))


@pytest.mark.parametrize("shape", ["table", "list", "scroll"])
def test_a_delete_beside_the_candidates_ancestor_is_printed(shape: str) -> None:
    """Round 5 item 2: the Delete sits beside the candidate's parent or
    grandparent (a table of lines, a nested list, a labelled scroll
    area inside the item), which the candidate-only sibling test never
    looked at."""
    _shown_beside_delete(
        _nested_window(shape, "Invoice 0"), _nested_window(shape, "Invoice 99"), "Invoice 99"
    )


def _mail_window(first: str) -> AxNode:
    def row(index: int) -> AxNode:
        text = AxNode(
            role="AXStaticText",
            key=102 + index * 10,
            value=first if index == 0 else f"Mail {index}",
        )
        actions = (
            AxNode(role="AXButton", key=104 + index * 10, title="Delete"),
            AxNode(role="AXButton", key=105 + index * 10, title="Flag"),
        )
        return AxNode(
            role="AXRow",
            key=100 + index * 10,
            children=(
                AxNode(role="AXCell", key=101 + index * 10, children=(text,)),
                AxNode(role="AXCell", key=103 + index * 10, children=actions),
            ),
        )

    toolbar = AxNode(
        role="AXToolbar",
        key=5,
        children=tuple(
            AxNode(role="AXButton", key=50 + at, title=title)
            for at, title in enumerate(["Compose", "Archive", "Reply"])
        ),
    )
    table = AxNode(
        role="AXTable", key=2, title="Inbox", children=tuple(row(index) for index in range(30))
    )
    scroll = AxNode(role="AXScrollArea", key=3, children=(table,))
    return AxNode(role="AXWindow", key=1, title="Mail", children=(toolbar, scroll))


def test_the_ancestor_rule_keeps_a_table_row_diff_small() -> None:
    """Round 5 guard: a changed mail row is still just its row (the
    marker plus the row's six lines of 186): the rows' siblings hold no
    control, and the toolbar sits above the table, where the rule stops.
    Passes before and after the change by design."""
    view, refs = view_of(_mail_window("Mail 0"))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(_mail_window("Mail 99"), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert shown.kind == "diff"
    assert "Mail 99" in shown.text
    assert len(shown.text.splitlines()) <= 7


def _chat_window(messages: int) -> AxNode:
    items = tuple(
        AxNode(
            role="AXGroup",
            key=100 + index,
            children=(AxNode(role="AXStaticText", key=200 + index, value=f"msg {index}"),),
        )
        for index in range(messages)
    )
    listing = AxNode(role="AXList", key=2, title="Messages", children=items)
    return AxNode(
        role="AXWindow",
        key=1,
        title="Chat",
        children=(
            AxNode(role="AXScrollArea", key=3, children=(listing,)),
            AxNode(role="AXTextArea", key=4, value="", focused=True),
            AxNode(role="AXButton", key=5, title="Send"),
        ),
    )


def test_the_ancestor_rule_keeps_a_new_chat_message_one_line() -> None:
    """Round 5 guard: Send sits beside the scroll area, above the
    messages list, where the rule stops; a new message stays a one-line
    diff. Passes before and after the change by design."""
    view, refs = view_of(_chat_window(20))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(_chat_window(21), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert shown.kind == "diff"
    assert "msg 20" in shown.text
    assert len(shown.text.splitlines()) == 2


def _form_window(name: str) -> AxNode:
    fields = tuple(
        AxNode(
            role="AXTextField",
            key=10 + index,
            title=f"Field {index}",
            value=name if index == 0 else f"v{index}",
            focused=index == 0,
        )
        for index in range(12)
    )
    submit = AxNode(role="AXButton", key=99, title="Submit")
    return AxNode(role="AXWindow", key=1, title="Form", children=(*fields, submit))


def test_typing_into_a_focused_field_stays_one_line() -> None:
    """Round 5 guard: the text-entry exception still makes typing into a
    focused field beside a Submit button a one-line diff. Passes before
    and after the change by design."""
    view, refs = view_of(_form_window("Ann"))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(_form_window("Anna"), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert shown.kind == "diff"
    assert "Anna" in shown.text
    assert len(shown.text.splitlines()) == 2
