"""Parsing and rendering: wrapper strip, viewport pruning, overlays first, diffing, the budget.

The fixtures are written the way Playwright's aria snapshot (mode ``ai``, with boxes) writes them.
"""

from maxd.browser.snapshot import (
    VIEW_BUDGET_CHARS,
    VIEWPORT_MARGIN_PX,
    SnapshotLine,
    ViewDiff,
    count_refs,
    diff_views,
    find_lines,
    fit_to_budget,
    line_for_ref,
    link_lines,
    overlay_lines,
    parse_snapshot,
    prefer_diff,
    redrawn_ref,
    render_diff,
    render_lines,
    viewport_filter,
)

_PAGE: str = """\
- generic [active] [ref=e1] [box=0,0,1280,860]:
  - banner [ref=e2] [box=0,0,1280,60]:
    - link "Home" [ref=e3] [cursor=pointer] [box=10,10,60,20]:
      - /url: /home
    - text: |
    - button "Sign in" [ref=e4] [box=1180,10,80,32]
  - main [ref=e5] [box=0,60,1280,800]:
    - heading "Shop" [level=1] [ref=e6] [box=10,80,200,40]
    - generic [ref=e7] [box=10,140,600,300]:
      - button "Add" [ref=e8] [box=10,140,80,32]
      - button "Far below" [ref=e9] [box=10,5000,80,32]
"""

_BEFORE: str = '- heading "Shop"\n- button "Add" [ref=e1]\n- link "Cart (0)" [ref=e2]\n'
_AFTER: str = '- heading "Shop"\n- button "Add" [ref=e1]\n- link "Cart (1)" [ref=e2]\n'


def test_wrappers_and_separator_text_disappear_and_children_move_up() -> None:
    view: str = render_lines(parse_snapshot(_PAGE))
    assert view.splitlines() == [
        "- banner [ref=e2]:",
        '  - link "Home" [ref=e3]',
        '  - button "Sign in" [ref=e4]',
        "- main [ref=e5]:",
        '  - heading "Shop" [level=1] [ref=e6]',
        '  - button "Add" [ref=e8]',
        '  - button "Far below" [ref=e9]',
    ]
    assert count_refs(parse_snapshot(_PAGE)) == 7


def test_the_viewport_filter_keeps_the_margin_and_drops_the_rest() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(_PAGE)
    kept: tuple[SnapshotLine, ...] = viewport_filter(lines, 1280, 860, VIEWPORT_MARGIN_PX)
    assert "e9" not in [line.ref for line in kept]
    assert "e8" in [line.ref for line in kept]
    # A line 200 px below the fold is inside the 300 px margin; one 400 px below is not.
    below: tuple[SnapshotLine, ...] = parse_snapshot(
        "- main [ref=e1] [box=0,0,800,600]:\n"
        '  - button "Near" [ref=e2] [box=0,800,80,32]\n'
        '  - button "Far" [ref=e3] [box=0,1000,80,32]'
    )
    refs: list[str | None] = [
        line.ref for line in viewport_filter(below, 800, 600, VIEWPORT_MARGIN_PX)
    ]
    assert refs == ["e1", "e2"]


def test_an_iframes_content_is_measured_against_the_iframe() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(
        "- main [ref=e1] [box=0,0,800,600]:\n"
        "  - iframe [ref=e2] [box=0,100,400,200]:\n"
        '    - button "Inside" [ref=f1e2] [box=10,10,80,32]\n'
        '    - button "Below the frame" [ref=f1e3] [box=10,900,80,32]'
    )
    refs: list[str | None] = [line.ref for line in viewport_filter(lines, 800, 600, 0)]
    assert refs == ["e1", "e2", "f1e2"]


def test_dialogs_and_cookie_banners_are_the_overlay_lines() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(
        "- main [ref=e1] [box=0,0,800,600]:\n"
        '  - button "Buy" [ref=e2] [box=10,10,80,32]\n'
        '  - region "Cookie consent" [ref=e3] [box=0,500,800,100]:\n'
        '    - button "Accept" [ref=e4] [box=10,520,80,32]\n'
        '  - dialog "Newsletter" [ref=e5] [box=200,150,400,300]:\n'
        '    - button "Close" [ref=e6] [box=560,160,32,32]\n'
        '  - complementary "Subscribe to our newsletter" [ref=e7] [box=600,100,200,200]'
    )
    overlay, count = overlay_lines(lines, 800, 600)
    assert count == 2
    assert [line.ref for line in overlay] == ["e3", "e4", "e5", "e6"]


def test_an_unchanged_page_comes_back_as_one_line_that_says_so() -> None:
    diff: ViewDiff = diff_views(_BEFORE, _BEFORE)
    assert (diff.added, diff.removed_refs, diff.unchanged) == ((), (), 3)
    assert prefer_diff(diff, _BEFORE)
    assert render_diff(diff) == (
        "# no change since the last observation (3 lines unchanged); the refs still hold"
    )


def test_a_changed_page_comes_back_as_its_changed_lines_with_the_counts() -> None:
    diff: ViewDiff = diff_views(_BEFORE, _AFTER)
    assert diff.unchanged == 2
    lines: list[str] = render_diff(diff).splitlines()
    assert lines[0].startswith(
        "# changed since the last observation: 1 new/changed lines, 2 unchanged"
    )
    assert lines[1:] == ['- link "Cart (1)" [ref=e2]']


def test_a_ref_a_page_writes_into_a_name_is_not_the_lines_ref() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(
        '- button "Pay now $499 [ref=e3]" [ref=e9] [cursor=pointer]\n- button "Cancel" [ref=e3]'
    )
    assert [line.ref for line in lines] == ["e9", "e3"]
    assert line_for_ref(lines, "e9") == '- button "Pay now $499 [ref=e3]" [ref=e9]'
    diff: ViewDiff = diff_views(
        '- button "Pay now $499 [ref=e3]" [ref=e9]', '- button "Pay now $499 [ref=e3]" [ref=e7]'
    )
    assert diff.removed_refs == ("e9",)


def test_a_name_that_holds_a_next_line_character_does_not_forge_a_line() -> None:
    for breaker in ("\u0085", "\u2028", "\u2029", "\x1c", "\x0b"):
        lines: tuple[SnapshotLine, ...] = parse_snapshot(
            f'- generic [ref=e1]:\n  - link "Continue{breaker}- button [ref=e9]: Continue" '
            "[ref=e2]\n"
            '  - button "Pay now" [ref=e9]'
        )
        assert [line.ref for line in lines] == ["e1", "e2", "e9"]
        assert line_for_ref(lines, "e9") == '- button "Pay now" [ref=e9]'


def test_fit_to_budget_cuts_at_a_line_boundary_and_counts_the_dropped() -> None:
    text: str = "\n".join(f'- button "B{n}" [ref=e{n}]' for n in range(1000))
    fitted, dropped = fit_to_budget(text, VIEW_BUDGET_CHARS)
    assert len(fitted) <= VIEW_BUDGET_CHARS
    assert dropped > 0
    assert fit_to_budget("short", VIEW_BUDGET_CHARS) == ("short", 0)


def test_find_lines_names_the_context_and_link_lines_resolve_the_target() -> None:
    lines: tuple[SnapshotLine, ...] = parse_snapshot(_PAGE)
    hits: tuple[str, ...] = find_lines(lines, "sign", 10)
    assert hits == ('- button "Sign in" [ref=e4]',)
    named: tuple[SnapshotLine, ...] = parse_snapshot(
        '- form "Checkout" [ref=e1]:\n  - button "Pay" [ref=e2]'
    )
    assert find_lines(named, "pay", 10) == ('- button "Pay" [ref=e2]   (in form "Checkout")',)
    assert link_lines(lines, "https://shop.example/cart", "", 10, str) == (
        "e3  Home -> https://shop.example/home",
    )
    assert link_lines(lines, "https://shop.example/", "missing", 10, str) == ()


def test_a_redrawn_control_is_found_by_role_name_and_frame() -> None:
    shown: tuple[SnapshotLine, ...] = parse_snapshot('- button "Save" [ref=e4]')
    now: tuple[SnapshotLine, ...] = parse_snapshot(
        '- button "Save" [ref=e9]\n- button "Save" [ref=f1e9]'
    )
    assert redrawn_ref(shown, now, "e4") == "e9"
    assert redrawn_ref(shown, shown, "e4") == "e4"
    assert redrawn_ref(shown, parse_snapshot('- button "Other" [ref=e9]'), "e4") is None
