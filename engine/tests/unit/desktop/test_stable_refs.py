"""Stable refs across builds: the ref table threaded through build_view.

The adapter gives every element a key that means the same element across reads, so a row
inserted above the others must not renumber them, and a ref the model read earlier still
names the same element.
"""

from maxd.desktop.view import (
    AxNode,
    DesktopView,
    RefTable,
    ViewLimits,
    build_view,
    diff,
    resolve_ref,
    skeleton,
)

LIMITS: ViewLimits = ViewLimits(max_chars=100000)


def rows(*items: tuple[int, str]) -> AxNode:
    """A window of button rows, each ``(key, title)`` in reading order."""
    return AxNode(
        role="AXWindow",
        key=1,
        title="Mail",
        children=tuple(AxNode(role="AXButton", key=key, title=title) for key, title in items),
    )


def refs_by_title(view: DesktopView) -> dict[str, int]:
    return {node.label: node.ref for node in view.nodes if node.label}


def test_inserting_a_row_above_keeps_refs() -> None:
    before, table = build_view(rows((10, "Alpha"), (11, "Beta"), (12, "Gamma")), LIMITS, RefTable())
    after, table = build_view(
        rows((13, "Inserted"), (10, "Alpha"), (11, "Beta"), (12, "Gamma")), LIMITS, table
    )
    assert refs_by_title(after)["Alpha"] == refs_by_title(before)["Alpha"]
    assert refs_by_title(after)["Beta"] == refs_by_title(before)["Beta"]
    assert refs_by_title(after)["Gamma"] == refs_by_title(before)["Gamma"]
    assert refs_by_title(after)["Inserted"] not in refs_by_title(before).values()
    text: str = diff(before, after)
    assert '"Inserted"' in text
    # The inserted button is an unfocused control sitting directly in
    # the window, so its context is the whole view (task 250 round 4:
    # only a focused control is its own context) and the diff prints
    # the buttons beside it too. The refs above are what this test is
    # about; they do not move.
    assert '"Alpha"' in text
    assert '"Beta"' in text
    assert '"Gamma"' in text
    assert "gone" not in text
    # A ref read from the first view still names the same element in the second.
    alpha = resolve_ref(after, refs_by_title(before)["Alpha"])
    assert alpha is not None and alpha.label == "Alpha" and alpha.key == 10


def test_a_removed_elements_ref_is_never_reused() -> None:
    before, table = build_view(rows((10, "Alpha"), (11, "Beta")), LIMITS, RefTable())
    beta_ref: int = refs_by_title(before)["Beta"]
    after, table = build_view(rows((10, "Alpha"), (12, "Gamma")), LIMITS, table)
    assert refs_by_title(after)["Gamma"] != beta_ref
    assert refs_by_title(after)["Gamma"] > beta_ref
    assert resolve_ref(after, beta_ref) is None
    # The table keeps the removed element's entry, so even if it returns it keeps its ref.
    assert table.by_key[11] == beta_ref
    back, _table = build_view(rows((10, "Alpha"), (11, "Beta")), LIMITS, table)
    assert refs_by_title(back)["Beta"] == beta_ref


def test_reordering_keeps_refs() -> None:
    before, table = build_view(rows((10, "Alpha"), (11, "Beta")), LIMITS, RefTable())
    after, _table = build_view(rows((11, "Beta"), (10, "Alpha")), LIMITS, table)
    assert refs_by_title(after) == refs_by_title(before)


def test_skeleton_keeps_the_stable_refs() -> None:
    root: AxNode = AxNode(
        role="AXWindow",
        key=1,
        title="Mail",
        children=(
            AxNode(
                role="AXGroup",
                key=2,
                title="Toolbar",
                children=(
                    AxNode(role="AXButton", key=3, title="Send"),
                    AxNode(role="AXButton", key=4, title="Archive"),
                ),
            ),
        ),
    )
    view, table = build_view(root, LIMITS, RefTable())
    bones: DesktopView = skeleton(view)
    assert bones.nodes
    for node in bones.nodes:
        resolved = resolve_ref(view, node.ref)
        assert resolved is not None and resolved.key == node.key
    # A second build with a row inserted above keeps the skeleton's refs too.
    grown: AxNode = AxNode(
        role="AXWindow",
        key=1,
        title="Mail",
        children=(
            AxNode(role="AXButton", key=5, title="New"),
            root.children[0],
        ),
    )
    view2, _table = build_view(grown, LIMITS, table)
    assert {node.ref for node in skeleton(view2).nodes} >= {node.ref for node in bones.nodes}
