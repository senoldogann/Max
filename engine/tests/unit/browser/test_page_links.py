"""Unit tests: the whole page's links for ``browser_links``, hidden ones left out (task 615)."""

from dataclasses import replace

from maxd.browser.driver.link_reach import reach_from
from maxd.browser.driver.types import RawSnapshot
from maxd.browser.snapshot import Box, parse_snapshot
from maxd.browser.snapshot.links import Viewport, page_links
from maxd.browser.view.render import render_links

_URL = "https://shop.example/list"
_SNAPSHOT = """- generic [ref=e1] [box=8,8,1264,3176]:
  - link "Visible" [ref=e2] [box=8,8,59,17]:
    - /url: /a
  - link "Skip" [ref=e3] [box=-9999,8,45,18]:
    - /url: /skip
  - link [aria-hidden] [ref=e4] [box=137,8,42,17]:
    - /url: /aria
    - text: Aria
  - link "Clipped" [ref=e5] [box=247,8,1,1]:
    - /url: /clip
  - link "Below" [ref=e6] [box=8,3166,57,17]:
    - /url: https://other.example/below
  - link "Script" [ref=e7] [box=69,30,15,17]:
    - /url: javascript:void(0)
  - link "Mail" [ref=e8] [box=84,30,30,17]:
    - /url: mailto:owner@example.com
  - iframe [ref=e9] [box=119,40,304,154]:
    - link "Framed" [ref=f1e2] [box=8,8,70,17]:
      - /url: https://in.example/frame
  - iframe [ref=e10] [box=119,2000,304,154]:
    - link "Framed below" [ref=f2e2] [box=8,8,70,17]:
      - /url: https://in.example/below
  - generic [aria-hidden] [ref=e11] [box=0,60,200,40]:
    - link "Inside hidden" [ref=e12] [box=0,60,90,17]:
      - /url: /inside"""
_VIEWPORT = Viewport(1280, 800, 0, 0)


def test_hidden_and_non_web_links_are_left_out_and_off_view_ones_marked() -> None:
    found = page_links(parse_snapshot(_SNAPSHOT), _URL, _VIEWPORT, 50, str)
    listed = [(link.ref, link.label, link.url, link.in_view) for link in found.links]
    assert listed == [
        ("e2", "Visible", "https://shop.example/a", True),
        ("e6", "Below", "https://other.example/below", False),
        ("f1e2", "Framed", "https://in.example/frame", True),
        # A frame outside the view puts its links outside it too.
        ("f2e2", "Framed below", "https://in.example/below", False),
    ]
    # Off the page's start, aria-hidden (itself or an ancestor) and clipped.
    assert found.hidden == 4
    assert found.total == 4


def test_a_page_scrolled_sideways_keeps_links_left_of_the_view() -> None:
    lines = parse_snapshot("""- link "Left" [ref=e1] [box=-300,8,40,17]:
  - /url: /left""")
    scrolled = page_links(lines, _URL, Viewport(1280, 800, 400, 0), 10, str)
    assert [(link.ref, link.in_view) for link in scrolled.links] == [("e1", False)]
    assert page_links(lines, _URL, _VIEWPORT, 10, str).hidden == 1


def test_the_limit_bounds_the_list_and_says_there_are_more() -> None:
    found = page_links(parse_snapshot(_SNAPSHOT), _URL, _VIEWPORT, 1, str)
    assert [link.ref for link in found.links] == ["e2"]
    assert found.total == 4
    rendered = render_links(_raw(_SNAPSHOT), 1, "n0nce", str)
    assert "# 4 links, the first 1;" in rendered.text
    assert rendered.refs == ("e2",)


def test_the_list_is_fenced_and_names_off_view_links() -> None:
    rendered = render_links(_raw(_SNAPSHOT), 50, "n0nce", str)
    assert rendered.text.startswith(f'<web_content nonce="n0nce" url="{_URL}">')
    assert "e2  Visible -> https://shop.example/a\n" in rendered.text
    assert "e6  Below -> https://other.example/below [off view]" in rendered.text
    assert "# 4 hidden links left out" in rendered.text
    assert rendered.refs == ("e2", "e6", "f1e2", "f2e2")


def test_a_page_without_links_says_so() -> None:
    rendered = render_links(_raw('- heading "Empty" [ref=e1] [box=0,0,10,10]'), 50, "n0nce", str)
    assert "# no visible web links on this page" in rendered.text
    assert rendered.refs == ()


def _raw(text: str) -> RawSnapshot:
    return RawSnapshot(
        text=text,
        url=_URL,
        title="List",
        viewport_width=1280,
        viewport_height=800,
        scroll_x=0,
        scroll_y=0,
        served_from=None,
        secret_refs=frozenset(),
    )


def test_links_no_scroll_reaches_are_hidden() -> None:
    """review-523-r1 MEDIUM: a link past where scrolling reaches (``left: 100000px`` on a
    page that cannot scroll sideways) and one fixed below the viewport were listed as
    [off view], though no scroll ever shows them."""
    lines = parse_snapshot("""- link "Far" [ref=e1] [box=100000,10,30,17]:
  - /url: /far
- link "Fixed" [ref=e2] [box=10,1283,40,17]:
  - /url: /fixed
- link "Below" [ref=e3] [box=8,2990,57,17]:
  - /url: /below
- link "Edge" [ref=e4] [box=1270,10,30,17]:
  - /url: /edge""")
    page = Viewport(1280, 800, 0, 0, (Box(100000, 10, 30, 17), Box(10, 1283, 40, 17)))
    found = page_links(lines, _URL, page, 10, str)
    assert [(link.ref, link.in_view) for link in found.links] == [
        ("e3", False),
        ("e4", True),
    ]
    assert found.hidden == 2
    # Without the reach read, only the older rules apply.
    assert page_links(lines, _URL, _VIEWPORT, 10, str).hidden == 0


def test_the_script_decides_reach_over_the_page_scroll() -> None:
    """found in review 523 r2: a link above the view inside a scrolled inner column sits
    before the page's start in viewport terms, yet scrolling the column reaches it; once the
    page's script has judged reach, only the boxes it names are hidden."""
    lines = parse_snapshot("""- link "Top" [ref=e1] [box=0,-3000,30,17]:
  - /url: /top""")
    assert page_links(lines, _URL, Viewport(1280, 800, 0, 0, ()), 10, str).hidden == 0
    assert page_links(lines, _URL, _VIEWPORT, 10, str).hidden == 1


def test_the_reach_facts_reach_the_rendered_list() -> None:
    raw = replace(
        _raw("""- link "Far" [ref=e1] [box=5000,10,30,17]:
  - /url: /far"""),
        unreachable_links=((5000, 10, 30, 17),),
    )
    rendered = render_links(raw, 10, "n0nce", str)
    assert "Far" not in rendered.text and "# 1 hidden links left out" in rendered.text


def test_reach_facts_of_the_wrong_shape_add_nothing() -> None:
    """review-523-r1 MEDIUM: the reach read is page script output; a bad shape keeps the
    snapshot as read, so only the other hiding rules apply."""
    raw = _raw('- link "A" [ref=e1] [box=8,8,59,17]:\n  - /url: /a')
    read = reach_from({"unreachable": [[1, 2, 3, 4]]}, raw)
    assert read.unreachable_links == ((1, 2, 3, 4),)
    bads: tuple[object, ...] = (None, [], {"unreachable": "1"}, {"width": 1, "height": 2})
    for bad in bads:
        assert reach_from(bad, raw) == raw
    assert reach_from({"unreachable": [[1, 2, True, 4]]}, raw) == raw
