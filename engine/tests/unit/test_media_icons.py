"""The site icon parser behind a card with no picture (task 882).

Found by the owner: cards without a product picture drew the site's initial.
The engine now names the site's own icon; these tests pin which icons a page
head yields, in what order, and which it refuses.
"""

from maxd.media.icons import (
    default_touch_icon,
    icons_from_html,
)

_PAGE = "https://shop.example/product/1"


def _head(body: str) -> str:
    return f"<!doctype html><html><head>{body}</head><body></body></html>"


def test_a_touch_icon_beats_a_plain_icon_and_resolves_against_the_page() -> None:
    html = _head(
        '<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png">'
        '<link rel="apple-touch-icon" href="/touch.png">'
    )
    assert icons_from_html(html, _PAGE) == [
        "https://shop.example/touch.png",
        "https://shop.example/favicon-32.png",
    ]


def test_larger_icons_come_first_within_their_kind() -> None:
    html = _head(
        '<link rel="icon" sizes="16x16" href="/16.png">'
        '<link rel="icon" sizes="192x192" href="/192.png">'
        '<link rel="shortcut icon" sizes="96x96" href="/96.png">'
    )
    assert icons_from_html(html, _PAGE) == [
        "https://shop.example/192.png",
        "https://shop.example/96.png",
        "https://shop.example/16.png",
    ]


def test_svg_and_ico_icons_are_never_named() -> None:
    html = _head(
        '<link rel="icon" href="/favicon.ico">'
        '<link rel="icon" type="image/svg+xml" href="/logo">'
        '<link rel="icon" href="/logo.svg">'
        '<link rel="icon" type="image/x-icon" href="/icon">'
    )
    assert icons_from_html(html, _PAGE) == []


def test_links_that_are_not_icons_and_links_in_the_body_are_ignored() -> None:
    html = (
        '<html><head><link rel="stylesheet" href="/site.css"></head>'
        '<body><link rel="icon" href="/late.png"></body></html>'
    )
    assert icons_from_html(html, _PAGE) == []


def test_base_href_and_non_http_addresses() -> None:
    html = _head(
        '<base href="https://cdn.example/assets/">'
        '<link rel="icon" href="data:image/png;base64,AAAA">'
        '<link rel="apple-touch-icon" href="touch.png">'
    )
    assert icons_from_html(html, _PAGE) == ["https://cdn.example/assets/touch.png"]


def test_the_default_touch_icon_sits_at_the_page_origin() -> None:
    assert default_touch_icon(_PAGE) == "https://shop.example/apple-touch-icon.png"
    assert default_touch_icon("https://shop.example:8443/a?b") == (
        "https://shop.example:8443/apple-touch-icon.png"
    )
    assert default_touch_icon("mailto:someone@example.com") is None
