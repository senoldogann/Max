"""Building a view: the bounded walk, pruning, labels, values and refs.

The fixtures are written the way the PyObjC adapter will hand a tree over: raw roles,
subroles, titles, values and frames, with the visible children of lists.
"""

from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Frame,
    RefTable,
    ViewLimits,
    build_view,
    render,
    resolve_ref,
)

LIMITS: ViewLimits = ViewLimits(max_chars=100000)


def window(children: tuple[AxNode, ...]) -> AxNode:
    return AxNode(
        role="AXWindow", key=1, title="Mail", frame=Frame(0, 0, 1200, 800), children=children
    )


def view_of(root: AxNode, limits: ViewLimits = LIMITS) -> DesktopView:
    view, _refs = build_view(root, limits, RefTable())
    return view


def test_refs_are_sequential_in_reading_order_from_an_empty_table() -> None:
    view: DesktopView = view_of(
        window(
            (
                AxNode(role="AXButton", key=100, title="Send"),
                AxNode(
                    role="AXGroup",
                    key=101,
                    children=(AxNode(role="AXButton", key=102, title="Archive"),),
                ),
            )
        )
    )
    assert [node.ref for node in view.nodes] == [1, 2, 3]
    assert render(view).splitlines()[1] == '  [a2] button "Send"'
    assert resolve_ref(view, "a3") is not None
    assert resolve_ref(view, 3) is not None
    assert resolve_ref(view, "3") is not None
    assert resolve_ref(view, "a99") is None
    assert resolve_ref(view, "nope") is None


def test_passthrough_and_decorative_nodes_emit_no_line() -> None:
    view: DesktopView = view_of(
        window(
            (
                AxNode(
                    role="AXSplitGroup",
                    key=301,
                    children=(
                        AxNode(role="AXImage", key=223),
                        AxNode(role="AXButton", key=203, title="Send"),
                    ),
                ),
            )
        ),
        LIMITS,
    )
    # The window emits (it has a title); the split group and the unlabelled image do not,
    # and the button keeps the indent the split group would have had.
    assert [(node.role, node.indent) for node in view.nodes] == [("AXWindow", 0), ("AXButton", 1)]


def test_pruned_roles_and_menu_separators_are_dropped_whole() -> None:
    view: DesktopView = view_of(
        window(
            (
                AxNode(
                    role="AXScrollBar",
                    key=204,
                    children=(AxNode(role="AXButton", key=205, title="Hidden"),),
                ),
                AxNode(
                    role="AXMenu",
                    key=302,
                    children=(
                        AxNode(role="AXMenuItem", key=206, title="Copy", value="cmd+c"),
                        AxNode(role="AXMenuItem", key=224),
                    ),
                ),
            )
        ),
        LIMITS,
    )
    assert [node.label for node in view.nodes] == ["Mail", "", "Copy"]
    assert '[a3] menuitem "Copy" (cmd+c)' in render(view)


def test_clip_drops_outside_subtrees_but_not_menus() -> None:
    limits: ViewLimits = ViewLimits(clip=Frame(0, 0, 1200, 800), max_chars=100000)
    view: DesktopView = view_of(
        window(
            (
                AxNode(role="AXButton", key=207, title="On screen", frame=Frame(10, 10, 80, 24)),
                AxNode(
                    role="AXButton", key=208, title="Scrolled away", frame=Frame(10, 900, 80, 24)
                ),
                AxNode(role="AXButton", key=209, title="No size", frame=Frame(10, 10, 0, 24)),
                AxNode(
                    role="AXMenu",
                    key=303,
                    frame=Frame(10, 900, 200, 300),
                    children=(
                        AxNode(
                            role="AXMenuItem", key=210, title="Copy", frame=Frame(10, 900, 200, 24)
                        ),
                    ),
                ),
            )
        ),
        limits,
    )
    assert [node.label for node in view.nodes] == ["Mail", "On screen", "", "Copy"]


def test_label_falls_back_to_description_then_subrole() -> None:
    view: DesktopView = view_of(
        window(
            (
                AxNode(role="AXButton", key=211, description="  Compose\nnew message "),
                AxNode(role="AXButton", key=212, subrole="AXCloseButton"),
            )
        ),
        LIMITS,
    )
    assert [node.label for node in view.nodes[1:]] == ["Compose new message", "close window"]


def test_values_by_role_and_secure_fields_never_carry_theirs() -> None:
    view: DesktopView = view_of(
        window(
            (
                AxNode(role="AXCheckBox", key=213, title="Wi-Fi", value=1.0),
                AxNode(role="AXDisclosureTriangle", key=214, title="Details", value=0.0),
                AxNode(role="AXSlider", key=215, title="Volume", value=0.5),
                AxNode(role="AXTextField", key=216, title="Search", value="x" * 200),
                AxNode(role="AXTextArea", key=217, title="Body", value="y" * 5000),
                # Task 250 re-check N7: a huge value is counted for every
                # text role, not only AXTextArea.
                AxNode(role="AXStaticText", key=305, title="Note", value="z" * 5000),
                AxNode(role="AXTextField", key=306, title="Field", value="w" * 5000),
                AxNode(role="AXPopUpButton", key=307, title="Choice", value="v" * 5000),
                AxNode(
                    role="AXTextField",
                    key=304,
                    subrole="AXSecureTextField",
                    title="Password",
                    value="hunter2",
                ),
            )
        ),
        LIMITS,
    )
    values: dict[str, str] = {node.label: node.value for node in view.nodes}
    assert values["Wi-Fi"] == "on"
    assert values["Details"] == "collapsed"
    assert values["Volume"] == "0.5"
    assert values["Search"] == "x" * 200  # carried whole; rendering clips it
    assert values["Body"] == "<5000 chars>"
    assert values["Note"] == "<5000 chars>"
    assert values["Field"] == "<5000 chars>"
    assert values["Choice"] == "<5000 chars>"
    assert values["Password"] == ""
    assert "hunter2" not in render(view)
    assert "securefield" in render(view)


def test_value_equal_to_label_is_not_repeated() -> None:
    view: DesktopView = view_of(
        window((AxNode(role="AXStaticText", key=218, title="Inbox", value="Inbox"),)),
        LIMITS,
    )
    assert view.nodes[1].value == ""
    assert render(view).splitlines()[1] == '  [a2] text "Inbox"'


def test_max_nodes_truncates_and_max_depth_stops_descending() -> None:
    many: AxNode = window(
        tuple(AxNode(role="AXButton", key=1000 + index, title=f"B{index}") for index in range(20))
    )
    view: DesktopView = view_of(many, ViewLimits(max_nodes=5))
    assert len(view.nodes) == 5
    assert view.truncated

    deep: AxNode = AxNode(role="AXButton", key=2000, title="bottom")
    for level in range(10):
        deep = AxNode(role="AXGroup", key=2001 + level, title="level", children=(deep,))
    shallow: DesktopView = view_of(deep, ViewLimits(max_depth=3))
    assert [node.label for node in shallow.nodes] == ["level", "level", "level", "level"]
    assert not shallow.truncated


def test_a_shared_child_is_walked_once() -> None:
    shared: AxNode = AxNode(role="AXButton", key=222, title="Send")
    view: DesktopView = view_of(window((shared, shared)), LIMITS)
    assert [node.label for node in view.nodes] == ["Mail", "Send"]
