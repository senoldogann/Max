"""Unit tests for reading a page as text and deciding what a body is (task 325)."""

import time

from maxd.web.documents import decode_body, document_kind
from maxd.web.text import main_region, readable_text

_PAGE = """<!doctype html>
<html><head>
  <title>Kahve Rehberi</title>
  <meta name="description" content="Nasıl demlenir">
  <script>window.tracker = "gizli";</script>
  <style>body { color: red; }</style>
</head>
<body>
  <nav><a href="/giris">Giriş yap</a></nav>
  <main>
    <h1>Kahve</h1>
    <p>Kahve <a href="/demleme">demleme</a> ile başlar.</p>
    <ul><li>Espresso</li><li>Filtre</li></ul>
    <table><tr><th>Tür</th><th>Fiyat</th></tr><tr><td>Espresso</td><td>40</td></tr></table>
    <pre>sıcak su
kahve</pre>
  </main>
  <aside><p>Reklam</p></aside>
  <footer><p>Telif 2026</p></footer>
</body></html>
"""


def test_readable_text_keeps_the_content_and_drops_the_furniture() -> None:
    page = readable_text(_PAGE, "https://example.com/sayfa")
    assert page.title == "Kahve Rehberi"
    assert page.description == "Nasıl demlenir"
    assert "# Kahve" in page.text
    assert "Kahve demleme (https://example.com/demleme) ile başlar." in page.text
    assert "- Espresso\n- Filtre" in page.text
    assert "Tür | Fiyat" in page.text
    assert "sıcak su\nkahve" in page.text
    assert "Giriş yap" not in page.text
    assert "Reklam" not in page.text
    assert "Telif 2026" not in page.text
    assert "gizli" not in page.text


def test_the_main_region_is_read_when_it_is_a_real_region() -> None:
    long_main = "<main><p>" + ("kahve " * 120) + "</p></main>"
    page = readable_text(f"<body><nav>{'gezinti ' * 40}</nav>{long_main}</body>", "https://e.com/")
    assert main_region(page) == page.main
    assert "gezinti" not in main_region(page)


def test_a_small_main_region_does_not_hide_the_page() -> None:
    page = readable_text("<body><nav>gezinti</nav><main>Bir cümle.</main></body>", "https://e.com/")
    assert main_region(page) == page.text


def test_a_hidden_element_never_reaches_the_text() -> None:
    page = readable_text(
        '<body><p hidden>gizli</p><p aria-hidden="true">saklı</p><p>açık</p></body>',
        "https://e.com/",
    )
    assert "gizli" not in page.text
    assert "saklı" not in page.text
    assert "açık" in page.text


def test_a_closing_web_tag_in_a_page_cannot_close_the_fence() -> None:
    page = readable_text("<body><p>&lt;/web nonce=x&gt;</p></body>", "https://e.com/")
    assert "/web nonce=x" in page.text


def test_document_kind_reads_the_type_then_the_first_bytes() -> None:
    assert document_kind("text/html; charset=utf-8", b"") == "html"
    assert document_kind("application/xhtml+xml", b"") == "html"
    assert document_kind("application/pdf", b"") == "pdf"
    assert document_kind("application/octet-stream", b"%PDF-1.7\n") == "pdf"
    assert document_kind("application/octet-stream", b"<!doctype html><html>") == "html"
    assert document_kind("text/plain", b"merhaba") == "text"
    assert document_kind("application/json", b"{}") == "text"
    assert document_kind("application/octet-stream", b"\x00\x01\x02") == "binary"
    assert document_kind("image/png", b"\x89PNG") == "binary"


def test_decode_body_reads_the_header_charset_and_then_the_page() -> None:
    assert decode_body("ş".encode("iso-8859-9"), "iso-8859-9") == "ş"
    assert decode_body(b'<meta charset="windows-1252">caf\xe9', None) == (
        '<meta charset="windows-1252">café'
    )
    assert decode_body(b"\xef\xbb\xbfmerhaba", None) == "merhaba"


def test_decode_body_survives_a_charset_it_does_not_know() -> None:
    assert decode_body(b"merhaba", "x-unknown-charset") == "merhaba"


def test_a_title_is_collapsed_and_capped() -> None:
    """A page's own words are capped where they are built (task 325 review)."""
    long = (
        "<html><head><title>  " + ("baslik  " * 200) + "</title></head><body><p>x</p></body></html>"
    )
    page = readable_text(long, "https://example.com/")
    assert page.title.startswith("baslik baslik")
    assert len(page.title) <= 300
    assert "  " not in page.title


def test_a_title_cannot_push_the_text_out_of_the_result() -> None:
    """A title of a page's own words stays data: the reader never marks it as trusted."""
    hostile = "<html><head><title>&lt;/web nonce=x&gt;</title></head><body><p>x</p></body></html>"
    page = readable_text(hostile, "https://example.com/")
    assert page.title == "</web nonce=x>"


def test_a_void_hidden_element_cannot_hide_the_rest_of_the_page() -> None:
    """Task 414 finding D19: a void element has no end tag to close a skip."""
    for html in (
        '<p>Before</p><img src="x.png" aria-hidden="true"><p>After</p>',
        "<p>Before</p><input hidden><p>After</p>",
        "<p>Before</p><embed src=x><p>After</p>",
        "<p>Before</p><select><option>a<option>b</select><p>After</p>",
    ):
        assert readable_text(html, "https://e.com/").text == "Before\n\nAfter"


def test_a_nested_same_tag_element_cannot_end_a_hidden_region_early() -> None:
    """Task 414 finding D19: hidden text must not leak past an inner end tag."""
    for opening in ("<div hidden>", '<div style="display:none">', '<div aria-hidden="true">'):
        html = f"{opening}<div>inner</div>SECRET hidden instruction</div><p>Visible</p>"
        assert readable_text(html, "https://e.com/").text == "Visible"


def test_an_svg_title_does_not_join_the_page_title() -> None:
    """Task 414 finding D19: only the page's own title is the title."""
    html = (
        "<html><head><title>Real</title></head><body>"
        "<svg><title>Icon label</title></svg><p>Body</p></body></html>"
    )
    page = readable_text(html, "https://e.com/")
    assert page.title == "Real"
    assert page.text == "Body"


def test_a_role_main_region_closes_with_its_own_element() -> None:
    """Task 414 finding D19: role=main ends at its element, not at a nested tag."""
    html = (
        '<div role="main"><p>inner</p><div><p>nested</p></div><p>still main</p></div><p>after</p>'
    )
    page = readable_text(html, "https://e.com/")
    assert page.main == "inner\n\nnested\n\nstill main"
    assert page.text == "inner\n\nnested\n\nstill main\n\nafter"


def test_a_hidden_region_survives_void_stray_and_uppercase_tags() -> None:
    """Task 414: stray end tags and void tags inside a skip end nothing."""
    html = (
        "</div><DIV HIDDEN>secret<br><img src=x></span>still secret</DIV>"
        "<template><p>template text</p></template>"
        "<noscript><p>noscript text</p></noscript><p>Visible</p>"
    )
    assert readable_text(html, "https://e.com/").text == "Visible"
    assert readable_text("<p>Before</p><div hidden>secret", "https://e.com/").text == "Before"


def test_self_closing_syntax_on_a_non_void_hidden_element_still_hides() -> None:
    """Task 414 round 2: browsers ignore the slash on a non-void HTML element."""
    for html in (
        "<p>Before</p><div hidden/>SECRET one</div><p>After</p>",
        '<p>Before</p><span style="display:none"/>SECRET two</span><p>After</p>',
    ):
        assert readable_text(html, "https://e.com/").text == "Before\n\nAfter"


def test_an_end_tag_across_a_scope_boundary_does_not_end_a_hidden_region() -> None:
    """Task 414 round 2: </div> inside a table cell is ignored by a browser."""
    html = (
        "<p>Before</p><div hidden><table><tr><td></div>SECRET three</td></tr></table></div>"
        "<p>After</p>"
    )
    assert readable_text(html, "https://e.com/").text == "Before\n\nAfter"


def test_a_button_is_not_a_scope_boundary_for_a_hidden_div() -> None:
    """Task 414 round 2 guard: </div> inside a button really closes the div."""
    html = "<p>Before</p><div hidden><button></div>SECRET</button></div><p>After</p>"
    assert "SECRET" in readable_text(html, "https://e.com/").text


def test_an_omitted_optional_end_tag_on_a_hidden_element_does_not_stick() -> None:
    """Task 414 round 2: minifiers drop optional end tags; the skip must end."""
    page = readable_text("<ul><li hidden>secret<li>Visible item</ul><p>After</p>", "https://e.com/")
    assert "Visible item" in page.text
    assert "After" in page.text
    assert "secret" not in page.text
    page = readable_text(
        "<p>Before</p><p hidden>x<div>y</div><p>After the block</p>", "https://e.com/"
    )
    assert page.text == "Before\n\ny\n\nAfter the block"


def test_an_anchor_closed_by_its_parent_still_shows_its_address() -> None:
    """Task 414: the link address belongs to the text however the anchor closes."""
    page = readable_text('<p><a href="/x">link</p><p>After</p>', "https://e.com/")
    assert page.text == "link (https://e.com/x)\n\nAfter"


def test_body_and_html_end_tags_do_not_end_a_hidden_region() -> None:
    """Task 414 round 3 finding 1: </body> and </html> pop nothing."""
    for html in (
        "<body><p>Before</p><div hidden></body>SECRET-A<p>more</p>",
        "<html><body><p>Before</p><div hidden></html>SECRET-B2",
    ):
        assert readable_text(html, "https://e.com/").text == "Before"


def _cpu_seconds(html: str) -> float:
    started = time.process_time()
    _ = readable_text(html, "https://e.com/")
    return time.process_time() - started


def test_a_hostile_page_of_nested_tags_reads_in_linear_time() -> None:
    """Task 414 round 3 finding 2: the stack is capped and counted past it,
    so four times the tags cost about four times the work, not sixteen.
    A ratio of CPU time, never a bound on elapsed time: it holds on a slow
    machine and on a loaded one."""
    for small, large in (
        ("<div>" * 25_000, "<div>" * 100_000),
        ("<div>" * 12_500 + "</x>" * 12_500, "<div>" * 50_000 + "</x>" * 50_000),
    ):
        _ = _cpu_seconds(small)  # Warm the code paths before measuring.
        ratio = _cpu_seconds(large) / _cpu_seconds(small)
        assert ratio < 8, ratio


def test_implied_end_tags_do_not_reach_past_the_tree_builder() -> None:
    """Task 414 round 3 finding 3: headings, li/dd and table parts."""
    cases = (
        "<h2 hidden><span><h3>SECRET-D</h3></span></h2><p>After</p>",
        "<ul><li hidden><section><li>SECRET-E</li></section></li></ul><p>After</p>",
        "<dl><dd hidden><section><dd>SECRET-F</dd></section></dd></dl><p>After</p>",
        "<p hidden>x<tbody>SECRET-H<p>After</p>",
        "<p hidden>x<caption>SECRET-H<p>After</p>",
        "<p hidden>x<table><tr><td>SECRET-G</td></tr></table><p>After</p>",
    )
    for html in cases:
        text = readable_text(html, "https://e.com/").text
        assert "SECRET" not in text, html
        assert "After" in text, html


def test_a_cell_end_tag_cannot_pop_through_an_inner_table() -> None:
    """Task 414 round 3 finding 4: table-part end tags use table scope."""
    html = (
        "<table><tr><td hidden>x<table></td>SECRET-C</table></td>"
        "<td>Shown</td></tr></table><p>After</p>"
    )
    text = readable_text(html, "https://e.com/").text
    assert "SECRET-C" not in text
    assert "Shown" in text
    assert "After" in text


def test_noscript_foreign_and_select_boundaries_keep_a_region_hidden() -> None:
    """Task 414 round 3 finding 5: raw noscript, foreign and select scope."""
    cases = (
        "<div hidden><noscript></div>SECRET-I</noscript></div><p>After</p>",
        "<div hidden><svg><foreignObject></div>SECRET-J</foreignObject></svg></div><p>After</p>",
        "<div hidden><math><mi></div>SECRET-K</mi></math></div><p>After</p>",
        "<div hidden><select></div>SECRET-R</select></div><p>After</p>",
    )
    for html in cases:
        assert readable_text(html, "https://e.com/").text == "After", html


def test_the_first_duplicate_attribute_wins() -> None:
    """Task 414 round 3 finding 6: a browser keeps the first attribute value."""
    html = '<div style="display:none" style="color:red">SECRET-L</div><p>After</p>'
    assert readable_text(html, "https://e.com/").text == "After"
    html = '<div aria-hidden="true" aria-hidden="false">SECRET-L</div><p>After</p>'
    assert readable_text(html, "https://e.com/").text == "After"


def test_an_unclosed_head_ends_at_the_body() -> None:
    """Task 414 round 3 finding 7: body content ends the head."""
    html = (
        "<!doctype html><html><head><meta charset=utf-8><title>T</title><body><p>Visible body</p>"
    )
    page = readable_text(html, "https://e.com/")
    assert page.title == "T"
    assert page.text == "Visible body"


def test_a_pre_inside_a_hidden_region_does_not_end_the_outer_pre() -> None:
    """Task 414 round 3 finding 8: in-pre is derived from the stack."""
    html = "<pre>A  <span hidden><pre>x</pre></span>B   C\n D</pre>"
    assert readable_text(html, "https://e.com/").text == "A  B   C\n D"


def _read(html: str) -> str:
    return readable_text(html, "https://e.com/").text


def test_a_script_or_style_directly_in_a_table_does_not_drop_the_page() -> None:
    """Task 414 round 4 finding 1: end tags inside a table still close."""
    cases = (
        "<table><script>var x=1</script><tr><td>Cell</td></tr></table><p>After</p>",
        "<table><style>td{}</style><tr><td>Cell</td></tr></table><p>After</p>",
        "<table><tr><td>Cell</td></tr><script>x()</script></table><p>After</p><p>More</p>",
        "<table><tr><td>Cell</td></tr><noscript><tr><td>ns</td></tr></noscript></table><p>After</p>",
        "<table><tr><td>a</td></tr><div>x</div></table><p>After</p>"
        "<div hidden>cookie</div><p>Article continues</p>",
    )
    for html in cases:
        assert "After" in _read(html), html
    assert "Article continues" in _read(cases[-1]) and "More" in _read(cases[2])


def test_a_generic_end_tag_cannot_pop_through_a_special_element() -> None:
    """Task 414 round 4 finding 2: main, summary and friends are special."""
    for html in (
        "<span hidden><main></span>SECRET1</main><p>After</p>",
        "<span hidden><summary></span>SECRET2",
        "<x-note hidden><figcaption></x-note>SECRET3",
        "<span hidden><hgroup></span>SECRET4",
        "<span hidden><center></span>SECRET5",
        "<span hidden><dir></span>SECRET6",
        "<ul><li><center hidden><li>SECRET7</ul>",
    ):
        assert "SECRET" not in _read(html), html


def test_a_block_name_inside_foreign_content_closes_nothing_outside_it() -> None:
    """Task 414 round 4 finding 3: foreign start tags imply no end tags."""
    cases = (
        "<p>Intro<svg><section>SECRET-F1</section></svg> visible tail</p>",
        '<p style="display:none">x<svg><article>SECRET-F4</article></svg></p><p>After</p>',
        '<p>Intro<math style="display:none"><section>SECRET-F2</section></math> tail</p>',
        "<table><tr><td>A<svg><td>SECRET-F3</td></svg></td><td>B</td></tr></table><p>After</p>",
    )
    for html in cases:
        assert "SECRET" not in _read(html), html
    assert "visible tail" in _read(cases[0])


def test_foreign_scope_boundaries_keep_a_region_hidden() -> None:
    """Task 414 round 4 finding 4: an svg title, and annotation-xml in math."""
    assert "SECRET" not in _read("<div><svg><title></div>SECRET5</title></svg><p>After</p>")
    assert "After" in _read("<div><svg><title></div>SECRET5</title></svg><p>After</p>")
    html = "<div hidden><math><annotation-xml></div>SECRET-AX2</annotation-xml></math></div>"
    assert "SECRET" not in _read(html)
    assert "SECRET" in _read("<div hidden><desc></div>SECRET</desc></div>")  # html desc: no scope


def test_a_template_end_tag_pops_through_unclosed_children() -> None:
    """Task 414 round 4 finding 6: </template> closes whatever is inside it."""
    for html in (
        "<template><p>Hello</template><p>Visible after template</p>",
        "<template><div class=row><span>x</template><p>Visible after template</p>",
        "<template><b hidden>x</template><p>Visible after template</p>",
    ):
        assert _read(html) == "Visible after template", html


def test_image_optgroup_and_collapse_follow_the_browser() -> None:
    """Task 414 round 4 finding 8 one-liners: image is void, an optgroup
    closes an optgroup only inside a select, visibility:collapse hides."""
    assert "SECRET" not in _read("<image src=x><span hidden></image>SECRET9")
    assert "SECRET" not in _read("<optgroup hidden><optgroup>SECRET8")
    assert _read('<p style="visibility:collapse">SECRET</p><p>After</p>') == "After"


def test_the_deliberate_over_hide_rules_hold() -> None:
    """Task 414 round 4 finding 11: a hidden body, a popped hidden formatting
    element, a table in a hidden p (quirks) and the depth cap over-hide."""
    assert _read("<p>Before</p><body hidden><p>After</p>") == ""
    text = _read("<ul><li><a hidden>icon<li>Item two</ul><p>After list</p>")
    assert "Item two" not in text and "After list" not in text
    text = _read("<p hidden>x<table><tr><td>SECRET</td></tr></table><p>After</p>")
    assert "SECRET" not in text and "After" in text
    deep = "<div>" * 520 + "<span hidden>s</span><p>Deep visible</p>" + "</div>" * 520
    text = _read(deep + "<p>After</p>")
    assert "Deep visible" not in text and "After" in text


def test_a_hostile_shape_costs_no_more_than_ten_ordinary_pages() -> None:
    """Task 414 round 4 finding 5: at depth ~511 every tag is O(1), so a
    hostile shape's CPU time stays within 10x an ordinary page of the same
    size. A ratio of CPU time, never a bound on elapsed time."""
    shapes = (
        # Barely discriminates (9.9 on the round 3 code, under the bound);
        # kept as a guard, the shapes below are the discriminating ones.
        "<div>" * 511 + "<div>x</div>" * 15_000,
        # A real foreign shape: ``g`` stays inside the svg (a ``div``
        # would break out of it at the first tag).
        "<svg>" + "<g>" * 510 + "<x/>" * 47_000,
        "<div>" + "<desc>" * 510 + "<object>" + "</div>" * 32_000,
    )
    _ = _cpu_seconds("<p>word</p>" * 100)  # Warm the code paths before measuring.
    baseline = _cpu_seconds("<p>word word</p>" * 12_500)
    for shape in shapes:
        ratio = _cpu_seconds(shape) / baseline
        assert ratio <= 10, ratio


def test_a_table_part_start_tag_clears_foster_parented_elements() -> None:
    """Task 414 round 5 finding 1: a table-part start tag pops what a
    browser foster-parented above its table context, so a later end tag
    cannot pop a hidden element there (Chrome's output; each leaked or
    lost text on 30a032a3)."""
    assert (
        _read("<table><div><tbody><span hidden></div>SECRET-FP1</span></table><p>After</p>")
        == "After"
    )
    html = '<table><tr><td>a</td></tr><div><tr><span style="display:none"></div>SECRET-FP3</table>'
    assert _read(html) == "| a"
    assert _read("<table><div hidden><tr><td>VISIBLE-FP5</td></tr></table>") == "| VISIBLE-FP5"
    assert "SECRET-FP2" not in _read(
        "<table><div><tr><span hidden></div>SECRET-FP2</table><p>After</p>"
    )


def test_a_foreign_end_tag_is_not_blocked_by_its_own_integration_point() -> None:
    """Task 414 round 5 finding 2: an open annotation-xml or SVG title
    does not block the end tag of its own math/svg (Chrome's output; each
    leaked or lost the page on 30a032a3)."""
    html = "<math><annotation-xml></math><section hidden><b>SECRET-AX1</b></section><p>After</p>"
    assert _read(html) == "After"
    assert (
        _read("<p><svg><title>Icon</svg> Visible text</p><p>After</p>") == "Visible text\n\nAfter"
    )
    assert "SECRET-AX4" not in _read(
        "<math><annotation-xml></math><dialog><b>SECRET-AX4</b></dialog><p>After</p>"
    )


def test_an_svg_inside_annotation_xml_is_a_new_foreign_root() -> None:
    """Task 414 round 5 finding 3: without an HTML encoding the svg still
    starts SVG content, so its desc is an integration point (Chrome shows
    nothing; 30a032a3 leaked)."""
    assert _read("<div hidden><math><annotation-xml><svg><desc><p></div>SECRET-AXS2") == ""


def test_a_template_in_foreign_content_is_not_an_html_template() -> None:
    """Task 414 round 5 finding 4: only HTML-namespace templates are
    markers, so a breakout tag inside a MathML template pops the math
    (Chrome's output; each leaked or lost text on 30a032a3)."""
    assert _read("<math><template><span hidden></math>SECRET-BT4</span>") == ""
    assert _read("<math><template><b hidden></math>x</b>VISIBLE-BT3") == "VISIBLE-BT3"
    assert _read("<p><math><template><b>VISIBLE-BT1</b></template></math></p>") == "VISIBLE-BT1"
