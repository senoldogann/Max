"""The pure view: pipeline order, overlays first, diff choice, the budget, fencing."""

from dataclasses import replace

from maxd.browser.driver import RawSnapshot
from maxd.browser.snapshot import VIEW_BUDGET_CHARS
from maxd.browser.view import RenderedView, render_find, render_view

_PAGE: str = """\
- generic [active] [ref=e1] [box=0,0,1280,800]:
  - main [ref=e2] [box=0,0,1280,800]:
    - heading "Shop" [level=1] [ref=e3] [box=10,10,200,40]
    - textbox "Name" [ref=e4] [box=10,60,200,24]
    - button "Go" [ref=e5] [box=10,100,80,32]
    - button "Far below" [ref=e6] [box=10,5000,80,32]
    - combobox "Color" [ref=e7] [box=10,140,160,24]:
      - option "Blue" [selected] [box=0,0,0,0]
      - option "Red" [box=0,0,0,0]
"""

_CHANGED: str = _PAGE.replace(
    '- button "Go" [ref=e5] [box=10,100,80,32]',
    '- button "Go" [ref=e5] [box=10,100,80,32]\n    - text: Hello Ada',
)


def _snapshot(text: str, url: str) -> RawSnapshot:
    return RawSnapshot(
        text=text,
        url=url,
        title="",
        viewport_width=1280,
        viewport_height=800,
        scroll_x=0,
        scroll_y=120,
        secret_refs=frozenset(),
    )


def test_the_full_view_is_fenced_budgeted_and_viewport_filtered() -> None:
    view: RenderedView = render_view(_snapshot(_PAGE, "https://shop.example/"), None, "nonce1")
    assert not view.is_diff
    assert len(view.text) <= VIEW_BUDGET_CHARS
    assert view.text.startswith('<web_content nonce="nonce1" url="https://shop.example/">')
    assert view.text.endswith('</web_content nonce="nonce1">')
    assert "# viewport 1280x800, scroll 0,120" in view.text
    assert '- textbox "Name" [ref=e4]' in view.text
    assert '- combobox "Color" [ref=e7]: options "Blue" [selected], "Red"' in view.text
    assert "Far below" not in view.text


def test_a_small_change_on_the_same_url_is_a_diff() -> None:
    first: RenderedView = render_view(_snapshot(_PAGE, "https://shop.example/"), None, "n1")
    second: RenderedView = render_view(
        _snapshot(_CHANGED, "https://shop.example/"), first.previous, "n2"
    )
    assert second.is_diff
    assert "Hello Ada" in second.text
    assert "# changed since the last observation" in second.text
    assert len(second.text) < len(first.text)


def test_a_url_change_is_the_full_view_not_a_diff() -> None:
    first: RenderedView = render_view(_snapshot(_PAGE, "https://shop.example/"), None, "n1")
    second: RenderedView = render_view(
        _snapshot(_CHANGED, "https://shop.example/other"), first.previous, "n2"
    )
    assert not second.is_diff
    assert '- heading "Shop"' in second.text
    assert "# changed since" not in second.text


def test_a_change_too_big_for_a_diff_is_the_full_view() -> None:
    first: RenderedView = render_view(_snapshot(_PAGE, "https://shop.example/"), None, "n1")
    replaced: str = "\n".join(
        f'- button "Other {n}" [ref=e{n}] [box=10,{n * 40},80,32]' for n in range(10)
    )
    second: RenderedView = render_view(
        _snapshot(replaced, "https://shop.example/"), first.previous, "n2"
    )
    assert not second.is_diff
    assert '- button "Other 9"' in second.text


def test_an_overlay_comes_before_the_page() -> None:
    page: str = (
        "- main [ref=e1] [box=0,0,800,600]:\n"
        '  - button "Buy" [ref=e2] [box=10,10,80,32]\n'
        '  - dialog "Newsletter" [ref=e3] [box=200,150,400,300]:\n'
        '    - button "Close" [ref=e4] [box=560,160,32,32]'
    )
    view: RenderedView = render_view(_snapshot(page, "https://shop.example/"), None, "n1")
    assert view.text.index("# overlay first (1 open):") < view.text.index('- button "Close"')
    assert view.text.index('- button "Close"') < view.text.index("# page:")
    assert view.text.index("# page:") < view.text.index('- button "Buy"')
    assert view.text.count('- button "Close"') == 1


def test_a_huge_page_fits_the_budget_and_says_what_was_dropped() -> None:
    page: str = "\n".join(
        f'- button "Button number {n} with a longish name" [ref=e{n}] [box=10,10,80,32]'
        for n in range(1000)
    )
    view: RenderedView = render_view(_snapshot(page, "https://shop.example/"), None, "n1")
    assert len(view.text) <= VIEW_BUDGET_CHARS
    assert "# truncated:" in view.text
    assert "more lines beyond the 9000-character budget" in view.text


def test_a_document_title_is_distinct_from_the_visible_heading_and_paragraph() -> None:
    raw = _PAGE.replace(
        '    - textbox "Name" [ref=e4] [box=10,60,200,24]',
        "    - paragraph [ref=e4] [box=10,60,200,24]: Store hours and directions.",
    )
    snapshot = replace(_snapshot(raw, "https://shop.example/"), title="  Local\n shop  ")
    view = render_view(snapshot, None, "n1")
    assert view.text.splitlines()[1:3] == [
        "# viewport 1280x800, scroll 0,120",
        "# document title: Local shop",
    ]
    assert '- heading "Shop" [level=1] [ref=e3]' in view.text
    assert "- paragraph [ref=e4]: Store hours and directions." in view.text
    assert view.text.endswith('</web_content nonce="n1">')


def test_a_long_title_does_not_consume_the_text_budget() -> None:
    snapshot = replace(_snapshot(_PAGE, "https://shop.example/"), title="a" * 10_000)
    view = render_view(snapshot, None, "n1")
    assert len(view.text) <= VIEW_BUDGET_CHARS
    assert '- heading "Shop" [level=1] [ref=e3]' in view.text
    assert "# document title: " + "a" * 299 + "…" in view.text


def test_document_title_changes_never_remove_control_refs() -> None:
    raw = _snapshot(_PAGE, "https://shop.example/")
    before = render_view(replace(raw, title="Parts [ref=e99]"), None, "n1")
    after = render_view(replace(raw, title="More parts"), before.previous, "n2")
    assert after.is_diff
    assert "# document title: More parts" in after.text
    assert "removed refs" not in after.text


_FIND_PAGE: str = """\
- main [ref=e1] [box=0,0,1280,800]:
  - heading "Shop" [level=1] [ref=e2] [box=10,10,200,40]
  - link "Cheap shoes" [ref=e3] [cursor=pointer] [box=10,5000,120,24]:
    - /url: /shoes?sort=price
  - button "Far below" [ref=e4] [box=10,5100,80,32]
"""


def test_find_searches_the_whole_page_and_resolves_link_targets() -> None:
    found = render_find(_snapshot(_FIND_PAGE, "https://shop.example/cart"), "shoes", "n1", str)
    assert found.text.startswith('<web_content nonce="n1" url="https://shop.example/cart">')
    assert found.text.endswith('</web_content nonce="n1">')
    assert len(found.text) <= VIEW_BUDGET_CHARS
    assert '- link "Cheap shoes" [ref=e3]' in found.text
    assert "e3  Cheap shoes -> https://shop.example/shoes?sort=price" in found.text
    assert found.refs == ("e3",)


def test_find_with_no_match_says_so_inside_the_fence() -> None:
    found = render_find(_snapshot(_FIND_PAGE, "https://shop.example/"), "missing", "n1", str)
    assert "# no matches on this page" in found.text
    assert found.refs == ()


def test_find_over_budget_says_search_narrower_and_names_the_limit() -> None:
    page = "\n".join(
        f'- button "shoes {"x" * 380} {n}" [ref=e{n}] [box=10,{n * 40},200,32]' for n in range(35)
    )
    found = render_find(_snapshot(page, "https://shop.example/"), "shoes", "n1", str)
    assert len(found.text) <= VIEW_BUDGET_CHARS
    assert "# 30 matching lines (the first 30; there may be more)" in found.text
    assert "# truncated:" in found.text
    assert "search with narrower text" in found.text
    assert "scroll with browser_act" not in found.text


_SECRET_PAGE: str = """\
- generic [active] [ref=e1] [box=0,0,1280,800]:
  - main [ref=e2] [box=0,0,1280,800]:
    - textbox "Name" [ref=e3] [box=10,60,200,24]: Ada
    - textbox "Password" [ref=e4] [box=10,100,200,24]: s3cret-value-123
    - textbox "Card" [ref=e5] [box=10,140,200,24]: "4242424242424242"
"""


def test_a_secret_field_value_is_hidden_in_the_view() -> None:
    snapshot = _snapshot(_SECRET_PAGE, "https://shop.example/")
    view = render_view(replace(snapshot, secret_refs=frozenset({"e4", "e5"})), None, "n1")
    assert "s3cret-value-123" not in view.text
    assert "4242424242424242" not in view.text
    assert '- textbox "Password" [ref=e4]: [hidden]' in view.text
    assert '- textbox "Card" [ref=e5]: [hidden]' in view.text
    # A field that is not secret still shows its value, and the field
    # itself stays findable and fillable by ref.
    assert '- textbox "Name" [ref=e3]: Ada' in view.text


def test_a_secret_field_value_is_hidden_in_find() -> None:
    snapshot = _snapshot(_SECRET_PAGE, "https://shop.example/")
    found = render_find(replace(snapshot, secret_refs=frozenset({"e4"})), "s3cret", "n1", str)
    assert found.text.startswith('<web_content nonce="n1"')
    assert "s3cret-value-123" not in found.text
    assert found.refs == ()
    named = render_find(replace(snapshot, secret_refs=frozenset({"e4"})), "Password", "n1", str)
    assert '- textbox "Password" [ref=e4]: [hidden]' in named.text
    assert named.refs == ("e4",)


def test_a_secret_field_value_stays_hidden_in_the_diff_base() -> None:
    first = render_view(
        replace(_snapshot(_SECRET_PAGE, "https://shop.example/"), secret_refs=frozenset({"e4"})),
        None,
        "n1",
    )
    assert "s3cret-value-123" not in first.text
    # The diff base is the hidden view, so a later diff cannot leak it either.
    assert "s3cret-value-123" not in first.previous.body
    second = render_view(
        replace(_snapshot(_SECRET_PAGE, "https://shop.example/"), secret_refs=frozenset({"e4"})),
        first.previous,
        "n2",
    )
    assert "s3cret-value-123" not in second.text
