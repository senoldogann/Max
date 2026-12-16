"""The card picture parser: a page head's og:image, twitter:image and JSON-LD.

Found while fixing task 626: the owner's four shoe cards were stored with
``image: null`` because the model reads pages through aria snapshots, which
carry no image addresses, while every page itself named one in its head.
These tests pin the order and the shapes a product page uses.
"""

from maxd.media.head import MAX_HTML_CHARS, image_from_html, social_images_from_html

_PAGE = "https://shop.example/product/1"


def _head(body: str) -> str:
    return f"<!doctype html><html><head>{body}</head><body></body></html>"


def test_og_image_is_read_and_resolved_against_the_page() -> None:
    html = _head('<meta property="og:image" content="/media/shoe.jpg">')
    assert image_from_html(html, _PAGE) == "https://shop.example/media/shoe.jpg"


def test_og_image_beats_twitter_and_json_ld() -> None:
    html = _head(
        '<meta property="og:image" content="https://cdn.example/og.png">'
        '<meta name="twitter:image" content="https://cdn.example/twitter.png">'
        '<script type="application/ld+json">'
        '{"@type":"Product","image":"https://cdn.example/ld.png"}'
        "</script>"
    )
    assert image_from_html(html, _PAGE) == "https://cdn.example/og.png"


def test_twitter_image_is_the_fallback() -> None:
    html = _head('<meta name="twitter:image" content="https://cdn.example/twitter.png">')
    assert image_from_html(html, _PAGE) == "https://cdn.example/twitter.png"


def test_json_ld_product_image_string_list_and_image_object() -> None:
    cases = (
        ('"image": "https://cdn.example/a.png"', "https://cdn.example/a.png"),
        ('"image": ["https://cdn.example/b.png"]', "https://cdn.example/b.png"),
        (
            '"image": {"@type": "ImageObject", "url": "https://cdn.example/c.png"}',
            "https://cdn.example/c.png",
        ),
        ('"image": [{"url": ["https://cdn.example/d.png"]}]', "https://cdn.example/d.png"),
    )
    for image, expected in cases:
        html = _head(f'<script type="application/ld+json">{{"@type":"Product",{image}}}</script>')
        assert image_from_html(html, _PAGE) == expected, image


def test_json_ld_product_inside_a_graph_is_read() -> None:
    html = _head(
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@graph":['
        '{"@type":"BreadcrumbList"},'
        '{"@type":"Product","image":{"url":"https://cdn.example/graph.png"}}]}'
        "</script>"
    )
    assert image_from_html(html, _PAGE) == "https://cdn.example/graph.png"


def test_meta_after_the_body_is_ignored() -> None:
    html = (
        "<html><head></head><body>"
        '<meta property="og:image" content="https://cdn.example/late.png">'
        "</body></html>"
    )
    assert image_from_html(html, _PAGE) is None


def test_malformed_json_ld_and_non_http_addresses_are_ignored() -> None:
    html = _head(
        '<script type="application/ld+json">{"@type":"Product",</script>'
        '<meta property="og:image" content="javascript:alert(1)">'
        '<meta name="twitter:image" content="https://cdn.example/found.png">'
    )
    assert image_from_html(html, _PAGE) == "https://cdn.example/found.png"


def test_only_the_bounded_start_of_a_page_is_read() -> None:
    padding = " " * MAX_HTML_CHARS
    html = _head(padding + '<meta property="og:image" content="https://cdn.example/late.png">')
    assert image_from_html(html, _PAGE) is None


def test_a_page_with_no_picture_gives_nothing() -> None:
    assert image_from_html(_head("<title>Only words</title>"), _PAGE) is None


def test_social_images_are_only_og_then_twitter() -> None:
    html = _head(
        '<meta name="twitter:image" content="https://cdn.example/t.png">'
        '<meta property="og:image" content="https://cdn.example/o.png">'
        '<script type="application/ld+json">{"@type":"Product","image":"/ld.png"}</script>'
    )
    assert social_images_from_html(html, _PAGE) == [
        "https://cdn.example/o.png",
        "https://cdn.example/t.png",
    ]
