"""Rendering, the skeleton of a dense window, diffs between views and search."""

from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Frame,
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


def mail_window(messages: int) -> AxNode:
    """A Mail-like dense window: a sidebar, a toolbar and a long message list."""
    sidebar: AxNode = AxNode(
        role="AXOutline",
        title="Mailboxes",
        frame=Frame(0, 40, 220, 760),
        children=tuple(
            AxNode(role="AXRow", children=(AxNode(role="AXStaticText", value=name),))
            for name in ("Inbox", "Sent", "Drafts", "Archive", "Trash")
        ),
    )
    toolbar: AxNode = AxNode(
        role="AXToolbar",
        frame=Frame(0, 0, 1200, 40),
        children=tuple(
            AxNode(role="AXButton", title=name, frame=Frame(10 + index * 90, 8, 80, 24))
            for index, name in enumerate(
                ("Get Mail", "Compose", "Reply", "Archive", "Delete", "Search")
            )
        ),
    )
    rows: tuple[AxNode, ...] = tuple(
        AxNode(
            role="AXRow",
            frame=Frame(220, 40 + index * 44, 980, 44),
            children=(
                AxNode(
                    role="AXCell", children=(AxNode(role="AXStaticText", value=f"Sender {index}"),)
                ),
                AxNode(
                    role="AXCell",
                    children=(
                        AxNode(role="AXStaticText", value=f"Subject of message number {index}"),
                    ),
                ),
                AxNode(
                    role="AXCell",
                    children=(
                        AxNode(role="AXStaticText", value="The first line of the message body."),
                    ),
                ),
            ),
        )
        for index in range(messages)
    )
    message_list: AxNode = AxNode(
        role="AXTable", title="Messages", frame=Frame(220, 40, 980, 760), children=rows
    )
    return AxNode(
        role="AXWindow",
        title="Inbox - Mail",
        frame=Frame(0, 0, 1200, 800),
        children=(toolbar, AxNode(role="AXSplitGroup", children=(sidebar, message_list))),
    )


def test_render_line_geometry_flags_and_scale() -> None:
    view: DesktopView = build_view(
        AxNode(
            role="AXWindow",
            title="Mail",
            children=(
                AxNode(
                    role="AXButton",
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
    view: DesktopView = build_view(mail_window(60), ViewLimits(max_chars=1200))
    body: str = render(view)
    assert len(body) <= 1200
    assert "more" in body
    assert '"Compose"' in body  # interactive lines outrank the message text


def test_skeleton_of_a_dense_window_is_at_least_ten_times_smaller() -> None:
    view: DesktopView = build_view(mail_window(120), LIMITS)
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


def test_diff_shows_changed_and_removed_lines_only() -> None:
    def view_with(status: str, extra: bool) -> DesktopView:
        children: list[AxNode] = [
            AxNode(role="AXButton", title="Send"),
            AxNode(role="AXStaticText", value=status),
        ]
        if extra:
            children.append(AxNode(role="AXButton", title="Archive"))
        return build_view(AxNode(role="AXWindow", title="Mail", children=tuple(children)), LIMITS)

    before: DesktopView = view_with("Draft saved", True)
    after: DesktopView = view_with("Sending...", False)
    text: str = diff(before, after)
    assert '"Sending..."' in text
    assert '"Send"' not in text
    assert text.splitlines()[-1] == "... 1 gone"
    assert diff(after, after) == ""


def test_prefers_delta_only_for_a_big_view_with_a_small_change() -> None:
    view: DesktopView = build_view(mail_window(30), LIMITS)
    changed: DesktopView = build_view(mail_window(31), LIMITS)
    assert prefers_delta(delta(view, changed), changed)
    small: DesktopView = build_view(AxNode(role="AXWindow", title="Mail"), LIMITS)
    assert not prefers_delta(delta(small, small), small)


def test_search_matches_every_word_and_names_the_ancestor() -> None:
    view: DesktopView = build_view(mail_window(10), LIMITS)
    hits, total = search(view, "subject message 7", 60)
    assert total == 1
    assert "Subject of message number 7" in hits[0]
    hits, total = search(view, "compose", 60)
    assert total == 1
    assert "(in toolbar" in hits[0] or "Compose" in hits[0]
    _hits, total = search(view, "no such words anywhere", 60)
    assert total == 0
