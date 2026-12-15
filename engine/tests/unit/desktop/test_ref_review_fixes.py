"""Task 396 / PR #331 independent review, on synthetic accessibility views."""

import asyncio
from dataclasses import replace
from time import monotonic

import pytest

from maxd.desktop.service import DesktopService, Snapshot
from maxd.desktop.view import AxNode, Presentation, ViewLimits, present
from unit.desktop.test_look import view_of
from unit.test_desktop_look import DenseDriver


def _comparison(before: AxNode, after: AxNode) -> tuple[Presentation, Presentation]:
    initial, refs = view_of(before)
    first = present(initial, None, False, frozenset(), frozenset())
    latest, _ = view_of(after, refs)
    return first, present(latest, initial, False, first.issued, first.expandable)


def _ref(text: str, label: str) -> str:
    line = next(line for line in text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


def web_window(heading: str, first_item: str = "Article 0", *, table: bool = False) -> AxNode:
    lists = tuple(
        AxNode(
            "AXList",
            10 + 100 * group,
            title=f"Section {group}",
            children=tuple(
                AxNode(
                    "AXRow",
                    11 + 100 * group + 3 * index,
                    children=(
                        AxNode(
                            "AXStaticText",
                            12 + 100 * group + 3 * index,
                            value=first_item if index == group == 0 else f"Article {index}",
                        ),
                        AxNode(
                            "AXButton",
                            13 + 100 * group + 3 * index,
                            title=f"Details {group}.{index}",
                        ),
                    ),
                )
                for index in range(12)
            ),
        )
        for group in range(2)
    )
    heading_row = AxNode("AXRow", 4, children=(AxNode("AXStaticText", 5, value=heading),))
    outer_role = "AXTable" if table else "AXScrollArea"
    sections = (
        tuple(AxNode("AXRow", 6 + index, children=(part,)) for index, part in enumerate(lists))
        if table
        else lists
    )
    outer = AxNode(outer_role, 2, children=(heading_row, *sections))
    return AxNode("AXWindow", 1, title="Reading list", children=(outer,))


@pytest.mark.parametrize("table", [False, True])
def test_a_direct_outer_edit_withdraws_omitted_nested_refs(table: bool) -> None:
    """PR #331 review: nested refs do not carry through their own outer scope edit."""
    first, diff = _comparison(
        web_window("Reading today", table=table), web_window("Reading tomorrow", table=table)
    )
    nested = _ref(first.text, "Details 1.0")
    assert diff.kind == "diff"
    assert f"[{nested}]" not in diff.text
    assert nested in diff.withdrawn
    assert nested not in diff.issued


def test_a_propagated_scope_edit_does_not_withdraw_omitted_sibling_refs() -> None:
    """PR #331 review: an inner edit is not an edit to the sibling's own ancestors."""
    first, diff = _comparison(web_window("Reading today"), web_window("Reading today", "Revised"))
    sibling = _ref(first.text, "Details 1.0")
    assert diff.kind == "diff"
    assert f"[{sibling}]" not in diff.text
    assert sibling in diff.issued
    assert sibling not in diff.withdrawn


def _draft_window(key: int, pane: AxNode) -> AxNode:
    # The sidebar gives the view enough elements to qualify for a diff.
    sidebar = AxNode(
        "AXOutline",
        10,
        title="Folders",
        children=tuple(
            AxNode("AXButton", 11 + index, title=f"Folder {index}") for index in range(12)
        ),
    )
    return AxNode("AXWindow", key, title="Draft", children=(pane, sidebar))


def test_same_length_long_text_is_fingerprinted_without_being_displayed() -> None:
    """PR #331 review: a long document body only invalidates refs when its content changes."""
    value = "Document paragraph. " * 250
    area = AxNode("AXTextArea", 3, title="Body", value=value)
    button = AxNode("AXButton", 4, title="Word count")
    pane = AxNode("AXScrollArea", 2, children=(area, button))
    root = _draft_window(1, pane)
    first, same = _comparison(root, root)
    preview = f"<{len(value)} chars>"
    assert preview in first.text
    assert "Document paragraph" not in first.text
    assert same.kind == "diff" and not same.has_changes
    assert not same.withdrawn
    assert same.issued == first.issued
    edited = replace(area, value=value[:-1] + ".")
    _, changed = _comparison(
        root, replace(root, children=(replace(pane, children=(edited, button)), root.children[1]))
    )
    assert changed.kind == "diff" and changed.has_changes
    assert "Document paragraph" not in changed.text
    assert changed.withdrawn == {_ref(first.text, "Word count"), _ref(first.text, "Body")}
    assert changed.issued == first.issued - changed.withdrawn


class _DepthCutDriver(DenseDriver):
    def read(self, app: str | None) -> Snapshot:
        subtree = AxNode("AXStaticText", 100, value="Below the configured depth")
        for index in range(ViewLimits().max_depth):
            subtree = AxNode("AXGroup", 101 + index, children=(subtree,))
        button = AxNode("AXButton", 3, title="Word count")
        pane = AxNode("AXScrollArea", 2, children=(button, subtree))
        root = _draft_window(self.window_key_value, pane)
        return Snapshot(self.front, 2, root, False)


def test_an_idle_depth_cut_recovers_on_the_look_that_withdraws_refs() -> None:
    """PR #331 review: an incomplete scope refreshes the same idle look, not the next one."""

    async def verify() -> None:
        service = DesktopService(_DepthCutDriver(), monotonic)
        try:
            first = await service.look(None, "fixture", str)
            ref = _ref(first, "Word count")
            same = await service.look(None, "fixture", str)
            assert "# no change" not in same
            assert _ref(same, "Word count") == ref
        finally:
            await service.close()

    asyncio.run(verify())
