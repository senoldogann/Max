"""Unit tests: the look diff context, round 7 (task 250).

Found by the PR #319 seventh re-check. Round 6 counted every pressable
node as acting beside data, even one that holds data itself (a pressable
item group, a pressable row, a pressable text), so lists and tables whose
items support ``AXPress`` fell to a full view. A pressable node now acts
only when it holds no data, like any other holder of controls.

The ``test_known_limit_…`` tests pin shapes the rule does not cover yet:
a control of the changed item keeps its ref and is not printed. They pass
today by design and show today's exact result, so task 396 (withdraw
every ref the diff does not print) changes them on purpose.
"""

from collections.abc import Callable

from maxd.desktop.view import AxNode, DesktopView, Presentation, present
from maxd.desktop.view.nodes import INTERACTIVE_ROLES, ViewNode
from unit.desktop.test_look import view_of

_ITEMS: int = 20


def _base(index: int) -> int:
    return 1000 + 50 * index


def _actable(node: ViewNode) -> bool:
    """What ``native_input.click`` can act on (``native_input.py``): an
    element listing ``AXPress``, or an interactive role. Kept apart from
    the diff rule's own predicate on purpose."""
    return node.role in INTERACTIVE_ROLES or "AXPress" in node.actions


def _look_twice(build: Callable[[str], AxNode]) -> tuple[Presentation, DesktopView]:
    """The second look's presentation after the first text changes from
    "Invoice 0" to "Invoice 99", and the second look's view."""
    view, refs = view_of(build("Invoice 0"))
    shown_first = present(view, None, False, frozenset(), frozenset())
    changed, _refs = view_of(build("Invoice 99"), refs)
    shown = present(changed, view, False, shown_first.issued, shown_first.expandable)
    return shown, changed


def _unshown(shown: Presentation, view: DesktopView, keys: range) -> tuple[str, ...]:
    """Refs of actable nodes with a key in ``keys`` that stay issued and
    are not printed."""
    return tuple(
        f"a{node.ref}"
        for node in view.nodes
        if node.key in keys
        and _actable(node)
        and f"a{node.ref}" in shown.issued
        and f"[a{node.ref}]" not in shown.text
    )


def _pressable_item_groups(first: str) -> AxNode:
    items = tuple(
        AxNode(
            role="AXGroup",
            key=_base(index),
            description=f"chat {index}",
            actions=("AXPress",),
            children=(
                AxNode(
                    role="AXStaticText",
                    key=_base(index) + 1,
                    value=first if index == 0 else f"Friend {index}",
                ),
                AxNode(role="AXStaticText", key=_base(index) + 2, value=f"last {index}"),
            ),
        )
        for index in range(_ITEMS)
    )
    body = AxNode(role="AXList", key=2, title="Chats", children=items)
    return AxNode(role="AXWindow", key=1, title="Chats", children=(body,))


def test_a_pressable_item_that_holds_data_does_not_widen_a_change() -> None:
    """Finding 1 (p2): a list of pressable labelled items, each holding a
    name and a last message, was a full view (62 lines); the changed item
    prints alone."""
    shown, view = _look_twice(_pressable_item_groups)

    assert len(view.nodes) == 62
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == 4, shown.text
    assert "Invoice 99" in shown.text
    assert not _unshown(shown, view, range(_base(0), _base(1))), shown.text


def _pressable_rows(first: str) -> AxNode:
    rows = tuple(
        AxNode(
            role="AXRow",
            key=_base(index),
            actions=("AXPress",),
            children=(
                AxNode(
                    role="AXCell",
                    key=_base(index) + 1,
                    children=(
                        AxNode(
                            role="AXStaticText",
                            key=_base(index) + 2,
                            value=first if index == 0 else f"File {index}",
                        ),
                    ),
                ),
            ),
        )
        for index in range(25)
    )
    body = AxNode(role="AXTable", key=2, title="Files", children=rows)
    return AxNode(role="AXWindow", key=1, title="Files", children=(body,))


def test_a_pressable_row_does_not_widen_a_change() -> None:
    """Finding 1 (p3): a table whose rows support ``AXPress`` was a full
    view (77 lines); the changed row prints alone."""
    shown, view = _look_twice(_pressable_rows)

    assert len(view.nodes) == 77
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == 4, shown.text
    assert "Invoice 99" in shown.text
    assert not _unshown(shown, view, range(_base(0), _base(1))), shown.text


def _sections_beside_back(first: str) -> AxNode:
    def section(at: int) -> AxNode:
        boxes = tuple(
            AxNode(
                role="AXCheckBox",
                key=1000 + at * 100 + box + 1,
                title=f"Option {at}.{box}",
                value=0.0,
            )
            for box in range(6)
        )
        text = AxNode(
            role="AXStaticText",
            key=1000 + at * 100 + 50,
            value=first if at == 0 else f"Explains section {at}",
        )
        return AxNode(
            role="AXGroup",
            key=1000 + at * 100,
            description=f"Section {at}",
            children=(text, *boxes),
        )

    back = AxNode(role="AXStaticText", key=5, value="Back", actions=("AXPress",))
    return AxNode(
        role="AXWindow",
        key=1,
        title="Settings",
        children=(back, *(section(at) for at in range(4))),
    )


def test_a_pressable_text_beside_sections_does_not_widen_a_change() -> None:
    """Finding 1 (p4): a pressable "Back" text beside four labelled
    sections was a full view (34 lines); the changed section prints
    alone."""
    shown, view = _look_twice(_sections_beside_back)

    assert len(view.nodes) == 34
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == 9, shown.text
    assert "Invoice 99" in shown.text
    assert "Option 0.5" in shown.text
    assert "Section 1" not in shown.text
    assert not _unshown(shown, view, range(1000, 1100)), shown.text


def _pressable_texts(first: str) -> AxNode:
    items = tuple(
        AxNode(
            role="AXGroup",
            key=_base(index),
            children=(
                AxNode(
                    role="AXStaticText",
                    key=_base(index) + 1,
                    value=first if index == 0 else f"Friend {index}",
                    actions=("AXPress",),
                ),
                AxNode(
                    role="AXStaticText",
                    key=_base(index) + 2,
                    value=f"last {index}",
                    actions=("AXPress",),
                ),
            ),
        )
        for index in range(_ITEMS)
    )
    body = AxNode(role="AXList", key=2, title="Chats", children=items)
    return AxNode(role="AXWindow", key=1, title="Chats", children=(body,))


def test_known_limit_an_item_whose_text_is_itself_pressable() -> None:
    """Finding 1 (p1): in a pruned list whose items are two pressable
    texts, a pressable text is data, not an acting sibling, so the changed
    text prints alone and the item's second text keeps its ref unprinted.
    Task 396 will withdraw that ref."""
    shown, view = _look_twice(_pressable_texts)

    assert len(view.nodes) == 42
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == 2, shown.text
    assert "Invoice 99" in shown.text
    second: str = next(f"a{node.ref}" for node in view.nodes if node.key == _base(0) + 2)
    assert second in shown.issued
    assert f"[{second}]" not in shown.text


def _hover_toolbar(first: str) -> AxNode:
    cards = tuple(
        AxNode(
            role="AXGroup",
            key=_base(index),
            description=f"Message {index}",
            children=(
                AxNode(
                    role="AXStaticText",
                    key=_base(index) + 1,
                    value=first if index == 0 else f"text {index}",
                ),
            ),
        )
        for index in range(_ITEMS)
    )
    bar = AxNode(
        role="AXToolbar",
        key=_base(0) + 40,
        children=(
            AxNode(role="AXButton", key=_base(0) + 10, title="Delete"),
            AxNode(role="AXButton", key=_base(0) + 11, title="Reply"),
        ),
    )
    body = AxNode(
        role="AXScrollArea",
        key=2,
        children=(AxNode(role="AXGroup", key=3, children=(bar, *cards)),),
    )
    return AxNode(role="AXWindow", key=1, title="Chat", children=(body,))


def test_known_limit_an_item_toolbar_that_is_the_only_bar_at_window_level() -> None:
    """Finding 2 (f): message 0's hover toolbar, pruned up to the window
    beside 20 labelled messages, is the window's only bar, so it is taken
    to act on the selection; the changed message prints alone and the
    toolbar's Delete and Reply keep their refs unprinted. Task 396 will
    withdraw those refs."""
    shown, view = _look_twice(_hover_toolbar)

    assert len(view.nodes) == 44
    assert shown.kind == "diff"
    assert len(shown.text.splitlines()) == 3, shown.text
    assert "Invoice 99" in shown.text
    controls: tuple[str, ...] = tuple(
        f"a{node.ref}" for node in view.nodes if node.key in (_base(0) + 10, _base(0) + 11)
    )
    assert len(controls) == 2
    assert all(ref in shown.issued and f"[{ref}]" not in shown.text for ref in controls)
