"""Unit tests: the whole page's links for ``browser_links``, hidden ones left out (task 615)."""

from maxd.browser.driver.types import RawSnapshot
from maxd.browser.snapshot import parse_snapshot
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
    found = page_links(parse_snapshot(_SNAPSHOT), _URL, _VIEWPORT, 50)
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
    scrolled = page_links(lines, _URL, Viewport(1280, 800, 400, 0), 10)
    assert [(link.ref, link.in_view) for link in scrolled.links] == [("e1", False)]
    assert page_links(lines, _URL, _VIEWPORT, 10).hidden == 1


def test_the_limit_bounds_the_list_and_says_there_are_more() -> None:
    found = page_links(parse_snapshot(_SNAPSHOT), _URL, _VIEWPORT, 1)
    assert [link.ref for link in found.links] == ["e2"]
    assert found.total == 4
    rendered = render_links(_raw(_SNAPSHOT), 1, "n0nce")
    assert "# 4 links, the first 1;" in rendered.text
    assert rendered.refs == ("e2",)


def test_the_list_is_fenced_and_names_off_view_links() -> None:
    rendered = render_links(_raw(_SNAPSHOT), 50, "n0nce")
    assert rendered.text.startswith(f'<web_content nonce="n0nce" url="{_URL}">')
    assert "e2  Visible -> https://shop.example/a\n" in rendered.text
    assert "e6  Below -> https://other.example/below [off view]" in rendered.text
    assert "# 4 hidden links left out" in rendered.text
    assert rendered.refs == ("e2", "e6", "f1e2", "f2e2")


def test_a_page_without_links_says_so() -> None:
    rendered = render_links(_raw('- heading "Empty" [ref=e1] [box=0,0,10,10]'), 50, "n0nce")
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
