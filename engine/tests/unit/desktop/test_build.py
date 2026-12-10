"""Building a view: the bounded walk, pruning, labels, values and refs.

The fixtures are written the way the PyObjC adapter will hand a tree over: raw roles,
subroles, titles, values and frames, with the visible children of lists.
"""

from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Frame,
    ViewLimits,
    build_view,
    render,
    resolve_ref,
)

LIMITS: ViewLimits = ViewLimits(max_chars=100000)


def window(children: tuple[AxNode, ...]) -> AxNode:
    return AxNode(role="AXWindow", title="Mail", frame=Frame(0, 0, 1200, 800), children=children)


def test_refs_are_sequential_in_reading_order_from_first_ref() -> None:
    view: DesktopView = build_view(
        window(
            (
                AxNode(role="AXButton", title="Send"),
                AxNode(role="AXGroup", children=(AxNode(role="AXButton", title="Archive"),)),
            )
        ),
        ViewLimits(first_ref=41),
    )
    assert [node.ref for node in view.nodes] == [41, 42, 43]
    assert render(view).splitlines()[1] == '  [a42] button "Send"'
    assert resolve_ref(view, "a43") is not None
    assert resolve_ref(view, 43) is not None
    assert resolve_ref(view, "43") is not None
    assert resolve_ref(view, "a99") is None
    assert resolve_ref(view, "nope") is None


def test_passthrough_and_decorative_nodes_emit_no_line() -> None:
    view: DesktopView = build_view(
        window(
            (
                AxNode(
                    role="AXSplitGroup",
                    children=(
                        AxNode(role="AXImage"),
                        AxNode(role="AXButton", title="Send"),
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
    view: DesktopView = build_view(
        window(
            (
                AxNode(role="AXScrollBar", children=(AxNode(role="AXButton", title="Hidden"),)),
                AxNode(
                    role="AXMenu",
                    children=(
                        AxNode(role="AXMenuItem", title="Copy", value="cmd+c"),
                        AxNode(role="AXMenuItem"),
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
    view: DesktopView = build_view(
        window(
            (
                AxNode(role="AXButton", title="On screen", frame=Frame(10, 10, 80, 24)),
                AxNode(role="AXButton", title="Scrolled away", frame=Frame(10, 900, 80, 24)),
                AxNode(role="AXButton", title="No size", frame=Frame(10, 10, 0, 24)),
                AxNode(
                    role="AXMenu",
                    frame=Frame(10, 900, 200, 300),
                    children=(
                        AxNode(role="AXMenuItem", title="Copy", frame=Frame(10, 900, 200, 24)),
                    ),
                ),
            )
        ),
        limits,
    )
    assert [node.label for node in view.nodes] == ["Mail", "On screen", "", "Copy"]


def test_label_falls_back_to_description_then_subrole() -> None:
    view: DesktopView = build_view(
        window(
            (
                AxNode(role="AXButton", description="  Compose\nnew message "),
                AxNode(role="AXButton", subrole="AXCloseButton"),
            )
        ),
        LIMITS,
    )
    assert [node.label for node in view.nodes[1:]] == ["Compose new message", "close window"]


def test_values_by_role_and_secure_fields_never_carry_theirs() -> None:
    view: DesktopView = build_view(
        window(
            (
                AxNode(role="AXCheckBox", title="Wi-Fi", value=1.0),
                AxNode(role="AXDisclosureTriangle", title="Details", value=0.0),
                AxNode(role="AXSlider", title="Volume", value=0.5),
                AxNode(role="AXTextField", title="Search", value="x" * 200),
                AxNode(role="AXTextArea", title="Body", value="y" * 5000),
                AxNode(
                    role="AXTextField",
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
    assert values["Search"] == "x" * 80
    assert values["Body"] == "<5000 chars>"
    assert values["Password"] == ""
    assert "hunter2" not in render(view)
    assert "securefield" in render(view)


def test_value_equal_to_label_is_not_repeated() -> None:
    view: DesktopView = build_view(
        window((AxNode(role="AXStaticText", title="Inbox", value="Inbox"),)),
        LIMITS,
    )
    assert view.nodes[1].value == ""
    assert render(view).splitlines()[1] == '  [a2] text "Inbox"'


def test_max_nodes_truncates_and_max_depth_stops_descending() -> None:
    many: AxNode = window(tuple(AxNode(role="AXButton", title=f"B{index}") for index in range(20)))
    view: DesktopView = build_view(many, ViewLimits(max_nodes=5))
    assert len(view.nodes) == 5
    assert view.truncated

    deep: AxNode = AxNode(role="AXButton", title="bottom")
    for _ in range(10):
        deep = AxNode(role="AXGroup", title="level", children=(deep,))
    shallow: DesktopView = build_view(deep, ViewLimits(max_depth=3))
    assert [node.label for node in shallow.nodes] == ["level", "level", "level", "level"]
    assert not shallow.truncated


def test_a_shared_child_is_walked_once() -> None:
    shared: AxNode = AxNode(role="AXButton", title="Send")
    view: DesktopView = build_view(window((shared, shared)), LIMITS)
    assert [node.label for node in view.nodes] == ["Mail", "Send"]
