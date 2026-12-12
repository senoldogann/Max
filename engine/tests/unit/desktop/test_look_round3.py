"""Unit tests: the look diff context, round 3 (task 250).

Found by the PR #319 second re-check: with unlabelled item groups (the
usual SwiftUI and web layout, pruned from the built view) a diff printed
only the changed text line and kept the item's Delete ref actable beside
data it was never shown with, and the context fallback made the diff
quadratic on a scrolled list. Each test here fails on that code.
"""

import importlib

import pytest

from maxd.desktop.view import AxNode, Frame, RefTable, ViewLimits, ViewNode, build_view, present
from unit.desktop.test_look import view_of


def _item(index: int, value: str, labelled: bool) -> AxNode:
    text = AxNode(role="AXStaticText", key=101 + index * 10, value=value)
    head: AxNode = (
        AxNode(role="AXGroup", key=103 + index * 10, description="Title", children=(text,))
        if labelled
        else text
    )
    return AxNode(
        role="AXGroup",
        key=100 + index * 10,
        children=(head, AxNode(role="AXButton", key=102 + index * 10, title="Delete")),
    )


def _window(shape: str, first_value: str) -> AxNode:
    labelled = shape == "list"
    items = tuple(
        _item(index, first_value if index == 0 else f"Invoice {index}", labelled)
        for index in range(20)
    )
    if shape == "list":
        body = AxNode(role="AXList", key=2, title="Invoices", children=items)
        return AxNode(role="AXWindow", key=1, title="Invoices", children=(body,))
    body = AxNode(
        role="AXScrollArea",
        key=2,
        children=(AxNode(role="AXGroup", key=3, children=items),),
    )
    title = "Invoices" if shape == "scroll" else ""
    return AxNode(role="AXWindow", key=1, title=title, children=(body,))


@pytest.mark.parametrize("shape", ["scroll", "untitled", "list"])
def test_a_diff_never_keeps_a_delete_beside_unshown_changed_data(shape: str) -> None:
    view, refs = view_of(_window(shape, "Invoice 0"))
    first = present(view, None, False, frozenset(), frozenset())
    delete_ref = next(
        f"a{node.ref}" for node in view.nodes if node.role == "AXButton" and node.label == "Delete"
    )
    assert delete_ref in first.issued

    changed, _refs = view_of(_window(shape, "Invoice 99"), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert not (
        shown.kind == "diff" and delete_ref in shown.issued and f"[{delete_ref}]" not in shown.text
    )
    # The changed data and the Delete beside it are shown together, or
    # the whole view is: either way the model sees what Delete acts on.
    assert "Invoice 99" in shown.text
    assert f"[{delete_ref}]" in shown.text


def test_the_changed_marker_says_selection_is_not_shown() -> None:
    def window(value: str) -> AxNode:
        rows = tuple(
            AxNode(
                role="AXRow",
                key=100 + index * 10,
                children=(
                    AxNode(
                        role="AXStaticText",
                        key=101 + index * 10,
                        value=value if index == 0 else f"Invoice {index}",
                    ),
                    AxNode(role="AXButton", key=102 + index * 10, title="Delete"),
                ),
            )
            for index in range(20)
        )
        table = AxNode(role="AXTable", key=2, title="Invoices", children=rows)
        return AxNode(role="AXWindow", key=1, title="Invoices", children=(table,))

    view, refs = view_of(window("Invoice 0"))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(window("Invoice 99"), refs)
    shown = present(changed, view, False, first.issued, first.expandable)

    assert shown.kind == "diff"
    assert shown.marker.endswith("; selection is not shown")


def test_a_scrolled_list_builds_each_context_subtree_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Work, not wall time: 1,000 items all moved, one context root."""

    def window(down: float) -> AxNode:
        items = tuple(
            AxNode(
                role="AXGroup",
                key=100 + index * 10,
                frame=Frame(0, index * 20 + down, 400, 20),
                children=(
                    AxNode(
                        role="AXStaticText",
                        key=101 + index * 10,
                        value=f"Row {index}",
                        frame=Frame(0, index * 20 + down, 200, 20),
                    ),
                    AxNode(
                        role="AXButton",
                        key=102 + index * 10,
                        title="Open",
                        frame=Frame(200, index * 20 + down, 80, 20),
                    ),
                ),
            )
            for index in range(1000)
        )
        body = AxNode(role="AXList", key=2, title="L", children=items)
        return AxNode(role="AXWindow", key=1, title="Big", children=(body,))

    limits = ViewLimits(max_chars=8000, max_nodes=5000)
    view, refs = build_view(window(0), limits, RefTable())
    changed, _refs = build_view(window(5), limits, refs)

    roots: list[int] = []
    diff_module = importlib.import_module("maxd.desktop.view.diff")
    real_subtree = diff_module.subtree_range

    def counting(nodes: tuple[ViewNode, ...], root: int) -> range:
        roots.append(root)
        return real_subtree(nodes, root)

    monkeypatch.setattr(diff_module, "subtree_range", counting)
    delta = diff_module.delta(view, changed)

    assert len(delta.changed) > 1000
    # One distinct context root (the list), built once for the delta,
    # however many changed lines sit in it.
    assert len(roots) == len(set(roots)) == 1
