"""Unit tests: the look diff's promise over a generated matrix of shapes (task 250).

The promise: after a diffed look, every control of a reused item whose
data changed is either printed or no longer issued, so the model never
acts on a ref beside data it has not seen. Each combination builds a
window of 20 items reused by position, changes only item 0's data, and
checks the promise with one helper.

Dimensions:

- container: a labelled ``AXList``; an ``AXTable`` of ``AXRow`` items; an
  ``AXOutline`` of rows; an unlabelled scroll area > unlabelled group; an
  ``AXTable`` whose cells are its direct children (each item is a data
  cell and an actions cell, no row).
- where the item's data sits: bare in the item; inside a labelled group;
  inside an unlabelled group; two labelled groups deep.
- where the item's Delete sits: a bare sibling of the data; inside a
  labelled group ("Actions"); inside an ``AXToolbar``; inside an unlabelled
  group; two wrappers deep (a labelled group > an unlabelled group > a
  labelled group); in another cell of the row; a pressable ``AXCell``
  named "Delete" (``AXPress``, a role outside ``INTERACTIVE_ROLES``) in a
  labelled group ("Actions").
- what changes in item 0: a static text; a text field focused in both
  looks; a text field that is not focused.

Skipped: "in another cell of the row" for the list and scroll containers
(their items have no rows or cells to put it in) and for the row-less
table (its items are always two cells, so the placement is the same as a
bare Delete in the second cell). 5 x 4 x 7 x 3 = 420 combinations, 36
skipped, 384 run.

"Controls" here are what the model can click (:func:`_actable`): the
desktop service acts on any issued ref whatever its role, so a pressable
cell is checked like a button.
"""

from dataclasses import dataclass

import pytest

from maxd.desktop.view import AxNode, DesktopView, Presentation, present
from maxd.desktop.view.nodes import INTERACTIVE_ROLES, ViewNode
from unit.desktop.test_look import view_of

CONTAINERS: tuple[str, ...] = ("list", "table", "outline", "scroll", "cells")
DATA_AT: tuple[str, ...] = ("bare", "labelled", "unlabelled", "deep")
DELETE_AT: tuple[str, ...] = (
    "bare",
    "labelled",
    "toolbar",
    "unlabelled",
    "deep",
    "cell",
    "pressable",
)
CHANGES: tuple[str, ...] = ("text", "focused", "field")
ITEMS: int = 20
# Keys of item i are 1000 + 50 * i .. 1000 + 50 * i + 49.
_ITEM_KEYS: int = 50
# The marker line, plus ancestors of item 0 a context may print above it.
_SLACK_LINES: int = 3
# How many of the run combinations print the whole view instead of a diff.
# A ceiling, not a target: a rule that narrows more contexts may lower it.
FULL_VIEW_CEILING: int = 204


@dataclass(frozen=True, slots=True)
class Shape:
    container: str
    data_at: str
    delete_at: str
    change: str

    def name(self) -> str:
        return f"{self.container}-{self.data_at}-{self.delete_at}-{self.change}"


def _runs(shape: Shape) -> bool:
    return shape.delete_at != "cell" or shape.container in {"table", "outline"}


SHAPES: tuple[Shape, ...] = tuple(
    shape
    for shape in (
        Shape(container, data_at, delete_at, change)
        for container in CONTAINERS
        for data_at in DATA_AT
        for delete_at in DELETE_AT
        for change in CHANGES
    )
    if _runs(shape)
)


def _data(shape: Shape, index: int, base: int, first: str) -> AxNode:
    text: str = first if index == 0 else f"Invoice {index}"
    if shape.change == "text":
        return AxNode(role="AXStaticText", key=base, value=text)
    return AxNode(
        role="AXTextField",
        key=base,
        value=text,
        focused=shape.change == "focused" and index == 0,
    )


def _data_part(shape: Shape, index: int, base: int, first: str) -> AxNode:
    data: AxNode = _data(shape, index, base + 1, first)
    if shape.data_at == "labelled":
        return AxNode(role="AXGroup", key=base + 2, description="Info", children=(data,))
    if shape.data_at == "unlabelled":
        return AxNode(role="AXGroup", key=base + 2, children=(data,))
    if shape.data_at == "deep":
        inner = AxNode(role="AXGroup", key=base + 3, description="Detail", children=(data,))
        return AxNode(role="AXGroup", key=base + 2, description="Info", children=(inner,))
    return data


def _delete_part(shape: Shape, base: int) -> AxNode:
    if shape.delete_at == "pressable":
        cell = AxNode(role="AXCell", key=base + 10, title="Delete", actions=("AXPress",))
        return AxNode(role="AXGroup", key=base + 11, description="Actions", children=(cell,))
    delete = AxNode(role="AXButton", key=base + 10, title="Delete")
    if shape.delete_at == "labelled":
        return AxNode(role="AXGroup", key=base + 11, description="Actions", children=(delete,))
    if shape.delete_at == "toolbar":
        return AxNode(role="AXToolbar", key=base + 11, children=(delete,))
    if shape.delete_at == "unlabelled":
        return AxNode(role="AXGroup", key=base + 11, children=(delete,))
    if shape.delete_at == "deep":
        inner = AxNode(role="AXGroup", key=base + 13, description="More", children=(delete,))
        middle = AxNode(role="AXGroup", key=base + 12, children=(inner,))
        return AxNode(role="AXGroup", key=base + 11, description="Actions", children=(middle,))
    return delete


def _item(shape: Shape, index: int, first: str) -> tuple[AxNode, ...]:
    """Item ``index`` as the container's children: one node, or two cells
    for the row-less table."""
    base: int = 1000 + _ITEM_KEYS * index
    data: AxNode = _data_part(shape, index, base, first)
    delete: AxNode = _delete_part(shape, base)
    if shape.container == "cells":
        return (
            AxNode(role="AXCell", key=base + 20, children=(data,)),
            AxNode(role="AXCell", key=base + 21, children=(delete,)),
        )
    if shape.container in {"table", "outline"}:
        cells: tuple[AxNode, ...] = (
            (
                AxNode(role="AXCell", key=base + 20, children=(data,)),
                AxNode(role="AXCell", key=base + 21, children=(delete,)),
            )
            if shape.delete_at == "cell"
            else (AxNode(role="AXCell", key=base + 20, children=(data, delete)),)
        )
        return (AxNode(role="AXRow", key=base, children=cells),)
    return (AxNode(role="AXGroup", key=base, children=(data, delete)),)


def window(shape: Shape, first: str) -> AxNode:
    items: tuple[AxNode, ...] = tuple(
        node for index in range(ITEMS) for node in _item(shape, index, first)
    )
    roles: dict[str, str] = {
        "list": "AXList",
        "table": "AXTable",
        "outline": "AXOutline",
        "cells": "AXTable",
    }
    if shape.container == "scroll":
        body = AxNode(
            role="AXScrollArea", key=2, children=(AxNode(role="AXGroup", key=3, children=items),)
        )
    else:
        body = AxNode(role=roles[shape.container], key=2, title="Items", children=items)
    return AxNode(role="AXWindow", key=1, title="Items", children=(body,))


@dataclass(frozen=True, slots=True)
class Outcome:
    view: DesktopView
    shown: Presentation


def look_twice(shape: Shape) -> Outcome:
    view, refs = view_of(window(shape, "Invoice 0"))
    first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(window(shape, "Invoice 99"), refs)
    shown = present(changed, view, False, first.issued, first.expandable)
    assert "Invoice 99" in shown.text
    return Outcome(view=changed, shown=shown)


def _item_zero(view: DesktopView) -> tuple[str, ...]:
    """Refs of item 0's emitted nodes."""
    return tuple(f"a{node.ref}" for node in view.nodes if 1000 <= node.key < 1000 + _ITEM_KEYS)


def _actable(node: ViewNode) -> bool:
    """What the model can act on. It mirrors what ``native_input.click``
    accepts (``native_input.py:68-84``: ``AXPress``, or an interactive
    role), not the diff rule's own predicate, so narrowing that rule
    cannot narrow this check with it."""
    return node.role in INTERACTIVE_ROLES or "AXPress" in node.actions


def assert_item_zero_controls_shown(outcome: Outcome) -> None:
    """Every control of item 0 the model can still act on is printed, or
    the look is a full view."""
    if outcome.shown.kind != "diff":
        return
    controls: tuple[str, ...] = tuple(
        f"a{node.ref}"
        for node in outcome.view.nodes
        if 1000 <= node.key < 1000 + _ITEM_KEYS and _actable(node)
    )
    unshown: list[str] = [
        ref
        for ref in controls
        if ref in outcome.shown.issued and f"[{ref}]" not in outcome.shown.text
    ]
    assert not unshown, outcome.shown.text


def assert_diff_is_item_sized(outcome: Outcome) -> None:
    """The other items' controls are not what made the diff long: a diff is
    at most item 0's lines plus a little."""
    if outcome.shown.kind != "diff":
        return
    lines: int = len(outcome.shown.text.splitlines())
    assert lines <= len(_item_zero(outcome.view)) + _SLACK_LINES, outcome.shown.text


@pytest.mark.parametrize("shape", SHAPES, ids=Shape.name)
def test_a_changed_item_never_keeps_a_control_unshown(shape: Shape) -> None:
    outcome: Outcome = look_twice(shape)
    assert_item_zero_controls_shown(outcome)
    assert_diff_is_item_sized(outcome)


def test_the_matrix_falls_back_to_a_full_view_no_more_than_counted() -> None:
    """A cost ceiling over the whole matrix: the rule keeps a diff where
    an item's controls can be told apart from its neighbours'."""
    full: int = sum(1 for shape in SHAPES if look_twice(shape).shown.kind != "diff")
    assert len(SHAPES) == 384
    assert full <= FULL_VIEW_CEILING
