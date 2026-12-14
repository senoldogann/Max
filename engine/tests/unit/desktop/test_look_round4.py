"""Unit tests: the look diff context, round 4 (task 250).

Found by the PR #319 third re-check: the control exception and the
"holds a control" test still let a diff print changed data without the
Delete beside it (the item's data was itself a control, or the control
the surviving group held was not the Delete), the outermost-group rule
skipped the real outermost groups of an untitled window, and
``_holds_control`` rescanned a subtree for every changed line, making
the diff quadratic again. The sibling rule closes the first three: a
candidate context is accepted only when none of its siblings in the
built view is a control, otherwise the context goes up one level.
"""

import importlib

import pytest

from maxd.desktop.view import AxNode, Frame, RefTable, ViewLimits, ViewNode, build_view, present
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


def _control_item(index: int, control: AxNode) -> AxNode:
    return AxNode(
        role="AXGroup",
        key=100 + index * 10,
        children=(control, AxNode(role="AXButton", key=102 + index * 10, title="Delete")),
    )


def _control_window(kind: str, titled: bool, first: str) -> AxNode:
    def control(index: int) -> AxNode:
        text = first if index == 0 else f"Invoice {index}"
        if kind == "checkbox":
            return AxNode(role="AXCheckBox", key=101 + index * 10, title=text, value=0.0)
        if kind == "textfield":
            return AxNode(role="AXTextField", key=101 + index * 10, value=text)
        return AxNode(role="AXLink", key=101 + index * 10, title=text)

    items = tuple(_control_item(index, control(index)) for index in range(20))
    body = AxNode(
        role="AXScrollArea",
        key=2,
        children=(AxNode(role="AXGroup", key=3, children=items),),
    )
    return AxNode(role="AXWindow", key=1, title="Invoices" if titled else "", children=(body,))


@pytest.mark.parametrize(
    ("kind", "titled"),
    [("checkbox", True), ("textfield", True), ("link", True), ("checkbox", False)],
)
def test_a_changed_control_never_keeps_the_delete_beside_it_unshown(
    kind: str, titled: bool
) -> None:
    """Round 4 item 1: the item's data is itself an unfocused control,
    so the control exception printed only it and kept Delete actable."""
    _shown_beside_delete(
        _control_window(kind, titled, "Invoice 0"),
        _control_window(kind, titled, "Invoice 99"),
        "Invoice 99",
    )


def _title_item(index: int, first: str) -> AxNode:
    text = AxNode(
        role="AXStaticText",
        key=101 + index * 10,
        value=first if index == 0 else f"Invoice {index}",
    )
    title = AxNode(
        role="AXGroup",
        key=103 + index * 10,
        description="Title",
        children=(text, AxNode(role="AXCheckBox", key=104 + index * 10, title="Star", value=0.0)),
    )
    return AxNode(
        role="AXGroup",
        key=100 + index * 10,
        children=(title, AxNode(role="AXButton", key=102 + index * 10, title="Delete")),
    )


def _title_window(shape: str, first: str) -> AxNode:
    items = tuple(_title_item(index, first) for index in range(20))
    if shape == "list":
        body = AxNode(role="AXList", key=2, title="Invoices", children=items)
    else:
        body = AxNode(
            role="AXScrollArea",
            key=2,
            children=(AxNode(role="AXGroup", key=3, children=items),),
        )
    return AxNode(role="AXWindow", key=1, title="Invoices", children=(body,))


@pytest.mark.parametrize("shape", ["list", "scroll"])
def test_a_group_holding_another_control_never_keeps_delete_unshown(shape: str) -> None:
    """Round 4 item 2(a): the surviving Title group holds a Star, not
    the Delete beside it, so "holds a control" chose it as context."""
    _shown_beside_delete(
        _title_window(shape, "Invoice 0"), _title_window(shape, "Invoice 99"), "Invoice 99"
    )


def _labelled_item_window(titled: bool, first: str) -> AxNode:
    items = tuple(
        AxNode(
            role="AXGroup",
            key=100 + index * 10,
            description="Item",
            children=_title_item(index, first).children,
        )
        for index in range(20)
    )
    body = AxNode(
        role="AXScrollArea",
        key=2,
        children=(AxNode(role="AXGroup", key=3, children=items),),
    )
    return AxNode(role="AXWindow", key=1, title="Invoices" if titled else "", children=(body,))


@pytest.mark.parametrize("titled", [True, False])
def test_the_outermost_group_is_found_in_an_untitled_window_too(titled: bool) -> None:
    """Round 4 item 2(b): in an untitled window the labelled Item groups
    sit at indent 0 and the indent test skipped them for the inner
    Title group, leaving Delete outside the printed context. The
    titled window was already safe and stays a diff."""
    _shown_beside_delete(
        _labelled_item_window(titled, "Invoice 0"),
        _labelled_item_window(titled, "Invoice 99"),
        "Invoice 99",
    )


def test_focused_typing_still_gives_a_diff() -> None:
    """Round 4: the control exception stays for a focused control, the
    typing case it was written for, even with buttons beside it."""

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

    view, refs = view_of(window("Draft"))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(window("Draft, edited"), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert shown.kind == "diff"
    assert "Draft, edited" in shown.text


def test_moved_texts_do_not_rescan_their_context_for_every_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 4 item 3, work not wall time: a labelled group holding
    1,000 moved texts with its only button last. Scanning the group
    for a control per changed line visits a million nodes; the sibling
    rule needs one pass, so visits stay linear in the view."""

    def window(down: float) -> AxNode:
        texts = tuple(
            AxNode(
                role="AXStaticText",
                key=100 + index,
                value=f"Row {index}",
                frame=Frame(0, index * 20 + down, 200, 20),
            )
            for index in range(1000)
        )
        main = AxNode(
            role="AXGroup",
            key=2,
            description="Main",
            children=(*texts, AxNode(role="AXButton", key=2000, title="Open")),
        )
        return AxNode(role="AXWindow", key=1, title="Big", children=(main,))

    limits = ViewLimits(max_chars=100000, max_nodes=5000)
    view, refs = build_view(window(0), limits, RefTable())
    changed, _refs = build_view(window(5), limits, refs)

    visits: list[int] = []
    diff_module = importlib.import_module("maxd.desktop.view.diff")
    real_subtree = diff_module.subtree_range

    def counting(nodes: tuple[ViewNode, ...], root: int) -> range:
        result = real_subtree(nodes, root)
        visits.append(len(result))
        return result

    monkeypatch.setattr(diff_module, "subtree_range", counting)
    delta = diff_module.delta(view, changed)

    assert len(delta.changed) > 1000
    assert sum(visits) <= 4 * len(changed.nodes)
