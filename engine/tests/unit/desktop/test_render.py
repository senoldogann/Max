"""Rendering, the skeleton of a dense window, diffs between views and search."""

from dataclasses import replace

from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Frame,
    RefTable,
    ViewLimits,
    build_view,
    delta,
    diff,
    prefers_delta,
    render,
    resolve_ref,
    search,
    skeleton,
)

LIMITS: ViewLimits = ViewLimits(max_chars=100000)


def view_of(root: AxNode, limits: ViewLimits = LIMITS) -> DesktopView:
    view, _refs = build_view(root, limits, RefTable())
    return view


def mail_window(messages: int) -> AxNode:
    """A Mail-like dense window: a sidebar, a toolbar and a long message list."""
    sidebar: AxNode = AxNode(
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
    toolbar: AxNode = AxNode(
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
    rows: tuple[AxNode, ...] = tuple(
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
    message_list: AxNode = AxNode(
        role="AXTable", key=513, title="Messages", frame=Frame(220, 40, 980, 760), children=rows
    )
    return AxNode(
        role="AXWindow",
        key=514,
        title="Inbox - Mail",
        frame=Frame(0, 0, 1200, 800),
        children=(toolbar, AxNode(role="AXSplitGroup", key=515, children=(sidebar, message_list))),
    )


def test_render_line_geometry_flags_and_scale() -> None:
    view: DesktopView = view_of(
        AxNode(
            role="AXWindow",
            key=516,
            title="Mail",
            children=(
                AxNode(
                    role="AXButton",
                    key=517,
                    title="Send",
                    frame=Frame(90, 328, 60, 24),
                    enabled=False,
                    focused=True,
                ),
            ),
        ),
        ViewLimits(scale=0.5, max_chars=100000),
    )
    assert render(view).splitlines()[1] == '  [a2] button "Send" @60,170 30x12 disabled focused'


def test_render_fits_the_budget_keeping_interactive_lines() -> None:
    view: DesktopView = view_of(mail_window(60), ViewLimits(max_chars=1200))
    body: str = render(view)
    assert len(body) <= 1200
    assert "more" in body
    assert '"Compose"' in body  # interactive lines outrank the message text


def test_skeleton_of_a_dense_window_is_at_least_ten_times_smaller() -> None:
    view: DesktopView = view_of(mail_window(120), LIMITS)
    full: str = render(view)
    bones: DesktopView = skeleton(view)
    skeleton_text: str = render(bones)
    assert len(skeleton_text) * 10 <= len(full), (len(skeleton_text), len(full))
    # Regions only, each saying what it holds; refs still resolve in the full view.
    assert "holds" in skeleton_text
    assert "Sender 42" not in skeleton_text
    for node in bones.nodes:
        assert node.holds is not None and node.holds > 0
        assert resolve_ref(view, node.ref) is not None
    table: list[str] = [line for line in skeleton_text.splitlines() if '"Messages"' in line]
    assert table and "to act on" in table[0]


def test_diff_shows_changed_lines_with_their_context() -> None:
    def view_with(status: str, extra: bool) -> DesktopView:
        children: list[AxNode] = [
            AxNode(role="AXButton", key=518, title="Send"),
            AxNode(role="AXStaticText", key=519, value=status),
        ]
        if extra:
            children.append(AxNode(role="AXButton", key=520, title="Archive"))
        return view_of(
            AxNode(role="AXWindow", key=521, title="Mail", children=tuple(children)), LIMITS
        )

    before: DesktopView = view_with("Draft saved", True)
    after: DesktopView = view_with("Sending...", False)
    text: str = diff(before, after)
    assert '"Sending..."' in text
    # The status text sits directly in the window with controls beside
    # it, so its context is the whole view (task 250 round 3): Send is
    # printed beside the changed data, never carried over unseen.
    assert '"Send"' in text
    assert text.splitlines()[-1] == "... 1 gone"
    assert diff(after, after) == ""


def test_prefers_delta_only_for_a_big_view_with_a_small_change() -> None:
    view: DesktopView = view_of(mail_window(30), LIMITS)
    changed: DesktopView = view_of(mail_window(31), LIMITS)
    assert prefers_delta(delta(view, changed), changed)
    small: DesktopView = view_of(AxNode(role="AXWindow", key=522, title="Mail"), LIMITS)
    assert not prefers_delta(delta(small, small), small)


def test_search_matches_every_word_and_names_the_ancestor() -> None:
    view: DesktopView = view_of(mail_window(10), LIMITS)
    hits, total = search(view, "subject message 7", 60, str)
    assert total == 1
    assert "Subject of message number 7" in hits[0]
    hits, total = search(view, "compose", 60, str)
    assert total == 1
    assert "(in toolbar" in hits[0] or "Compose" in hits[0]
    _hits, total = search(view, "no such words anywhere", 60, str)
    assert total == 0


def test_search_never_matches_or_prints_a_secure_value() -> None:
    # Task 354: even a view that somehow carries a secure value (the
    # build drops it) cannot be searched for it word by word.
    view: DesktopView = view_of(
        AxNode(
            role="AXWindow",
            key=900,
            title="Sign in",
            children=(
                AxNode(
                    role="AXTextField",
                    key=901,
                    subrole="AXSecureTextField",
                    title="Password",
                    value="hunter2",
                ),
            ),
        ),
        LIMITS,
    )
    carried = replace(
        view,
        nodes=tuple(
            replace(node, value="hunter2") if node.secure() else node for node in view.nodes
        ),
    )
    _hits, total = search(carried, "hunter2", 60, str)
    assert total == 0
    hits, total = search(carried, "password", 60, str)
    assert total == 1
    assert 'securefield "Password"' in hits[0]
    assert "hunter2" not in hits[0]
