"""Presenting a look: skeleton for dense windows, expand, diff on a repeat look."""

from dataclasses import replace

from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Frame,
    Presentation,
    RefTable,
    ViewLimits,
    build_view,
    expand_presentation,
    present,
)

LIMITS: ViewLimits = ViewLimits(max_chars=8500)


def mail_window(messages: int) -> AxNode:
    """A Mail-like dense window: a sidebar, a toolbar and a long message list."""
    sidebar = AxNode(
        role="AXOutline",
        key=501,
        title="Mailboxes",
        frame=Frame(0, 40, 220, 760),
        children=tuple(
            AxNode(
                role="AXRow",
                key=600 + index * 2,
                children=(AxNode(role="AXStaticText", key=601 + index * 2, value=name),),
            )
            for index, name in enumerate(("Inbox", "Sent", "Drafts", "Archive", "Trash"))
        ),
    )
    toolbar = AxNode(
        role="AXToolbar",
        key=504,
        frame=Frame(0, 0, 1200, 40),
        children=tuple(
            AxNode(
                role="AXButton",
                key=700 + index,
                title=name,
                frame=Frame(10 + index * 90, 8, 80, 24),
            )
            for index, name in enumerate(
                ("Get Mail", "Compose", "Reply", "Archive", "Delete", "Search")
            )
        ),
    )
    rows = tuple(
        AxNode(
            role="AXRow",
            key=1000 + index * 10,
            frame=Frame(220, 40 + index * 44, 980, 44),
            children=(
                AxNode(
                    role="AXCell",
                    key=1001 + index * 10,
                    children=(
                        AxNode(role="AXStaticText", key=1002 + index * 10, value=f"Sender {index}"),
                    ),
                ),
                AxNode(
                    role="AXCell",
                    key=1003 + index * 10,
                    children=(
                        AxNode(
                            role="AXStaticText",
                            key=1004 + index * 10,
                            value=f"Subject of message number {index}",
                        ),
                    ),
                ),
                AxNode(
                    role="AXCell",
                    key=1005 + index * 10,
                    children=(
                        AxNode(
                            role="AXStaticText",
                            key=1006 + index * 10,
                            value="The first line of the message body.",
                        ),
                    ),
                ),
            ),
        )
        for index in range(messages)
    )
    message_list = AxNode(
        role="AXTable", key=513, title="Messages", frame=Frame(220, 40, 980, 760), children=rows
    )
    return AxNode(
        role="AXWindow",
        key=514,
        title="Inbox - Mail",
        frame=Frame(0, 0, 1200, 800),
        children=(toolbar, AxNode(role="AXSplitGroup", key=515, children=(sidebar, message_list))),
    )


def view_of(root: AxNode, refs: RefTable | None = None) -> tuple[DesktopView, RefTable]:
    return build_view(root, LIMITS, refs or RefTable())


def dense() -> tuple[DesktopView, RefTable]:
    return view_of(mail_window(120))


def region_ref(presentation: Presentation, label: str) -> str:
    line: str = next(line for line in presentation.text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


def test_a_dense_window_is_presented_as_its_skeleton() -> None:
    view, _refs = dense()
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"
    assert shown.text.startswith("# dense window (860 elements): skeleton of its regions")
    assert "expand" in shown.text.splitlines()[0]
    assert "Sender 42" not in shown.text
    assert len(shown.text) < 1000
    # The regions shown are actable and each non-root region can be expanded;
    # the window itself is shown but never expandable, or expanding it could
    # only return the same skeleton.
    assert shown.expandable < shown.issued
    assert region_ref(shown, "Messages") in shown.expandable
    assert region_ref(shown, "Inbox - Mail") not in shown.expandable


def test_a_window_under_the_dense_threshold_is_presented_in_full() -> None:
    view, _refs = view_of(mail_window(30))
    assert len(view.nodes) == 230
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "full"
    assert "Sender 29" in shown.text
    assert shown.expandable == frozenset()


def test_a_flat_dense_window_without_regions_is_presented_in_full() -> None:
    # 300 buttons in one group: the skeleton would be the window alone, which
    # reads nothing and expands in a loop, so the fitted full view wins.
    root = AxNode(
        role="AXWindow",
        key=1,
        title="Flat",
        children=tuple(
            AxNode(role="AXButton", key=100 + index, title=f"Button {index}")
            for index in range(300)
        ),
    )
    view, _refs = view_of(root)
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "full"
    assert '"Button 0"' in shown.text
    assert len(shown.text) <= 8500


def test_expanding_a_region_reads_inside_it_and_keeps_the_other_regions() -> None:
    view, _refs = dense()
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    expanded: Presentation | None = expand_presentation(
        view, region_ref(shown, "Mailboxes"), shown.issued, shown.expandable
    )
    assert expanded is not None
    assert expanded.kind == "expanded"
    assert expanded.text.startswith("# expanded region [")
    assert '"Inbox"' in expanded.text
    assert "Sender 42" not in expanded.text
    # The skeleton's regions stay expandable and actable from the same view.
    assert expanded.expandable == shown.expandable
    assert expanded.issued > shown.issued


def test_expanding_a_dense_table_reads_its_rows_fitted_to_the_budget() -> None:
    view, _refs = dense()
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    expanded: Presentation | None = expand_presentation(
        view, region_ref(shown, "Messages"), shown.issued, shown.expandable
    )
    assert expanded is not None
    assert expanded.kind == "expanded"
    assert '"Sender 0"' in expanded.text
    assert len(expanded.text) <= 8500


def test_expanding_what_was_not_a_shown_region_is_refused() -> None:
    view, _refs = dense()
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    # A ref inside the table was never shown; neither was an invented one.
    inside: str = f"a{view.nodes[-1].ref}"
    assert expand_presentation(view, inside, shown.issued, shown.expandable) is None
    assert expand_presentation(view, "a9999", shown.issued, shown.expandable) is None


def test_expanding_a_region_with_dense_sub_regions_returns_its_skeleton() -> None:
    def panel(key: int, title: str) -> AxNode:
        return AxNode(
            role="AXGroup",
            key=key,
            title=title,
            children=tuple(
                AxNode(role="AXButton", key=key + 1 + index, title=f"{title} {index}")
                for index in range(160)
            ),
        )

    root = AxNode(
        role="AXWindow",
        key=1,
        title="Panels",
        children=(
            AxNode(
                role="AXSplitGroup",
                key=2,
                title="Main",
                children=(
                    AxNode(
                        role="AXGroup",
                        key=4,
                        title="Wrap",
                        children=(panel(1000, "Left"), panel(2000, "Right")),
                    ),
                    # A sibling, so Wrap is a region of its own rather than a wrapper of
                    # Main (a wrapper uses no skeleton level) and Left and Right sit
                    # below the first skeleton's three levels.
                    panel(4000, "Side"),
                ),
            ),
            AxNode(role="AXToolbar", key=3, children=(panel(3000, "Tools"),)),
        ),
    )
    view, _refs = view_of(root)
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"
    expanded: Presentation | None = expand_presentation(
        view, region_ref(shown, "Main"), shown.issued, shown.expandable
    )
    assert expanded is not None
    assert expanded.kind == "skeleton"
    assert "still dense" in expanded.text.splitlines()[0]
    assert '"Left"' in expanded.text and '"Right"' in expanded.text
    assert "Left 42" not in expanded.text
    # The sub-regions join the expandable set; the first skeleton's stay.
    assert expanded.expandable > shown.expandable


def test_a_repeat_look_withdraws_unprinted_refs_in_a_changed_region() -> None:
    view, refs = dense()
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    expanded: Presentation | None = expand_presentation(
        view, region_ref(first, "Mailboxes"), first.issued, first.expandable
    )
    assert expanded is not None
    changed_root: AxNode = mail_window(120)
    # Same tree, one sidebar label changed: rebuild with the same keys/refs.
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
        changed, view, expanded.skeleton_presented, expanded.issued, expanded.expandable
    )
    assert shown.kind == "diff"
    assert shown.text.startswith("# changed since your previous look: 2 new/changed lines")
    assert '"Inbox (3)"' in shown.text
    assert "Sender 42" not in shown.text
    # The selection-independent toolbar and other pane survive, but the
    # untouched rows of the changed sidebar stay withdrawn until printed.
    assert first.issued - {region_ref(first, "Mailboxes")} <= shown.issued
    assert expanded.issued - shown.issued == shown.withdrawn
    assert shown.withdrawn
    assert shown.expandable == expanded.expandable


def test_a_repeat_look_with_no_change_says_so() -> None:
    view, refs = dense()
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    again, _refs = view_of(mail_window(120), refs)
    shown: Presentation = present(
        again, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "diff"
    assert shown.text.startswith(
        "# no change in the elements shown since your previous look; selection is not shown"
    )
    assert "unchanged elsewhere in the window" in shown.text
    assert shown.issued == first.issued


def test_a_repeat_look_with_only_removals_is_a_diff_that_says_what_is_gone() -> None:
    view, refs = dense()
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    other, _refs = view_of(mail_window(60), refs)
    shown: Presentation = present(
        other, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "diff"
    assert "gone" in shown.text.splitlines()[0]
    assert "0 new/changed" not in shown.text


def test_a_truncated_view_is_never_diffed() -> None:
    view, refs = dense()
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    again, _refs = view_of(mail_window(120), refs)
    truncated: DesktopView = replace(again, truncated=True)
    shown: Presentation = present(
        truncated, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "skeleton"


def test_a_small_repeat_look_is_presented_in_full() -> None:
    # The delta rule: a small view is cheaper to read whole than as a diff.
    root = AxNode(
        role="AXWindow",
        key=1,
        title="Tiny",
        children=(AxNode(role="AXButton", key=2, title="Send"),),
    )
    view, refs = view_of(root)
    first: Presentation = present(view, None, False, frozenset(), frozenset())
    again, _refs = view_of(root, refs)
    shown: Presentation = present(
        again, view, first.skeleton_presented, first.issued, first.expandable
    )
    assert shown.kind == "full"
