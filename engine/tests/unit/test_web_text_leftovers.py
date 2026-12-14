"""Task 486 regression tests: the leftovers of the task 414 reviews.

Every expected output is what headless Chrome's ``body.innerText`` shows for
the input (checked 2026-12-14), in the reader's own line format.
"""

from maxd.web.text import readable_text


def _read(html: str) -> str:
    return readable_text(html, "https://e.com/").text


def test_a_popped_hidden_formatting_element_ends_at_its_end_tag() -> None:
    """Task 486 item 1 (round 3 finding 7): popped names, not a flag."""
    cases = (
        (
            '<p><a href="/c" hidden><div>Card image</div></a></p><p>Visible after card</p>',
            "Visible after card",
        ),
        (
            "<p><b hidden>x</p><p>y</b> Visible z</p><p>Visible after</p>",
            "Visible z\n\nVisible after",
        ),
        (
            "<table><tr><td><b hidden>x</td><td>Visible cell</td></tr></table><p>After</p>",
            "| | Visible cell\nAfter",
        ),
        ("<a hidden><div>inner</a> TEXT after", "TEXT after"),
        ("<b hidden><figcaption></b> text after", "text after"),
        ("<div><b hidden>x</div> mid </b> after", "after"),
        ("<b hidden><i hidden><div>x</i> mid</b> TEXT", "TEXT"),
    )
    for html, expected in cases:
        assert _read(html) == expected, html


def test_a_popped_hidden_formatting_element_still_hides_without_its_end_tag() -> None:
    """Task 486 item 1 guard: reconstruction hides until the end tag or a marker."""
    for html in (
        "<div><b hidden>x</div> mid <p>para</p>",
        "<div><b hidden>x</div><button>btn</button> TEXT",
        "<div><b hidden>x</div><table><tr><td>cell</td></tr></table> TEXT",
        "<b><div hidden>x</b>SECRET</div> TEXT",
    ):
        assert "mid" not in _read(html) and "para" not in _read(html), html
        assert "TEXT" not in _read(html) or html.endswith("TEXT"), html
    assert _read("<b><div hidden>x</b>SECRET</div> TEXT") == "TEXT"
    assert _read("<div><b hidden>x</div><button>btn</button> TEXT </b> after") == "after"


def test_a_foreign_end_tag_with_an_html_element_current_is_generic() -> None:
    """Task 486 item 2 (round 4 finding 6): the integration point blocks it."""
    cases = (
        '<svg><foreignObject><rt style="visibility:hidden"></foreignObject><big> TEXT',
        '<svg><desc><rt style="visibility:hidden"></desc><big> TEXT',
        "<math><mi><span hidden></mi> TEXT</span></math><p>After</p>",
        '<math><annotation-xml encoding="text/html"><span hidden></annotation-xml> TEXT</span>'
        "</math><p>After</p>",
    )
    for html in cases:
        assert "TEXT" not in _read(html), html
    assert _read(cases[2]).endswith("After")


def test_the_special_boundary_and_formatting_lists_are_filed_by_namespace() -> None:
    """Task 486 item 2 (round 4 finding 7): foreign names are not HTML names."""
    assert _read("<ms><math><thead></ms><style hidden><u> TEXT") == ""
    html = '<p><svg><a hidden href="#"><path d="M0"/></svg> Visible after icon</p>'
    assert _read(html) == "Visible after icon"


def test_frameset_nobr_and_the_adoption_agency_do_not_leak() -> None:
    """Task 486 item 3: round 3 inputs SECRET7, SECRET11 and SECRET12."""
    for html in (
        "<frameset><span hidden></frameset>SECRET7",
        "<nobr><nobr></nobr><span hidden></nobr>SECRET11",
        "<i hidden><x-a><i></x-a></i>SECRET12",
        "<b hidden><x-a><b></x-a></b>SECRET12b",
    ):
        assert "SECRET" not in _read(html), html
    # A second nobr or anchor closes the first, as a browser does.
    assert _read("<nobr hidden>x<nobr>Shown") == "Shown"
    assert (
        _read("<a hidden href=#><div>x</div><a href=/y>Shown</a> tail")
        == "Shown (https://e.com/y) tail"
    )
    assert "SECRET" not in _read("<nobr><b hidden>x<nobr>SECRET")
    assert "SECRET" not in _read("<a href=#><b hidden>x<a href=/y>SECRET")


def test_text_directly_in_a_hidden_table_is_foster_parented_out() -> None:
    """Task 486 item 3: foster-parented text is not inside the hidden table."""
    cases = (
        '<table style="visibility:collapse"> text<tr><td>cell</td></tr></table><p>After</p>',
        "<table hidden> text<tr><td>cell</td></tr></table><p>After</p>",
        "<div><table hidden> foster text<tr><td>cell</td></tr></table>tail</div>",
    )
    for html in cases:
        text = _read(html)
        assert "text" in text, html
        assert "cell" not in text, html
    # Text in a cell of a hidden table, or in a hidden element in the table,
    # stays hidden; so does foster text under a hidden ancestor.
    assert "cell" not in _read("<table hidden><tr><td>cell</td></tr></table>")
    assert "SECRET" not in _read(
        "<table hidden><span hidden>SECRET</span><tr><td>c</td></tr></table>"
    )
    assert "SECRET" not in _read("<div hidden><table>SECRET<tr><td>c</td></tr></table></div>")


def test_abrupt_comments_and_html_cdata_follow_the_browser() -> None:
    """Task 486 item 4 (round 3 finding 9): a parser pre-pass in the reader."""
    for html in (
        "<!--><div hidden>-->SECRET",
        "<!---><div hidden>-->SECRET",
        "<![CDATA[ x><div hidden> ]]>SECRET",
    ):
        assert "SECRET" not in _read(html), html
    assert "SECRET-A" in _read("<!--> SECRET-A --><p>After</p>")
    assert "SECRET-CD" in _read("<![CDATA[ a > SECRET-CD ]]><p>After</p>")
    # Guards: the same bytes inside a comment, a script or an attribute
    # change nothing, and CDATA in foreign content stays CDATA.
    assert _read("<!-- x <!--> SECRET-CM --><p>After</p>") == "SECRET-CM -->\n\nAfter"
    assert _read('<script>var s="<!-->";</script><p>After</p>') == "After"
    assert _read('<div title="<!-->">Visible</div>') == "Visible"
    assert _read("<div hidden><svg><![CDATA[</div>]]></svg>SECRET</div><p>After</p>") == "After"


def test_a_hidden_block_in_a_cell_does_not_split_the_row() -> None:
    """Task 486 item 5 (round 3 finding 10): flush only for visible elements."""
    html = "<table><tr><td>one<div hidden>secret</div>two</td><td>next</td></tr></table>"
    assert _read(html) == "| one two | next"
    html = "<table><tr><td><div hidden>h</div>Cell2</td><td>Next</td></tr></table>"
    assert _read(html) == "| Cell2 | Next"
    assert _read("<p>one<div hidden>secret</div>two</p>") == "one two"


def test_text_directly_in_an_unclosed_head_is_body_text() -> None:
    """Task 486 item 5 (round 3 finding 10): non-space text ends the head."""
    page = readable_text("<head><title>T</title>Welcome text<p>Body para</p>", "https://e.com/")
    assert page.title == "T"
    assert page.text == "Welcome text\n\nBody para"


def test_the_main_region_does_not_run_past_a_table() -> None:
    """Task 486 item 5 (round 3 finding 10): main ends where its element ends."""
    page = readable_text(
        "<main><table><div>x</div></table>tail</main><p>Outside</p>", "https://e.com/"
    )
    assert page.main == "x\n\ntail"
    assert "Outside" not in page.main


def test_foreign_text_outside_an_integration_point_is_not_rendered() -> None:
    """Task 486 item 2, from the fuzz: MathML text and annotation-xml."""
    assert _read("<math>SECRET</math><p>After</p>") == "After"
    assert _read("<math><mrow>SECRET</mrow></math><p>After</p>") == "After"
    assert _read("<math><mi>Shown</mi></math><p>After</p>") == "Shown\n\nAfter"
    html = '<math><annotation-xml encoding="text/html"><div>SECRET</div></annotation-xml></math>'
    assert "SECRET" not in _read(html + "<p>After</p>")


def test_a_closed_details_shows_only_its_first_summary() -> None:
    """Task 486, from the fuzz (round 3 finding 9): closed details."""
    html = "<details><summary>Sum</summary>SECRET</details><p>After</p>"
    assert _read(html) == "Sum\n\nAfter"
    assert _read("<details open><summary>Sum</summary>Shown</details>") == "Sum\n\nShown"
    html = "<details><summary>One</summary><summary>Two</summary>SECRET</details>"
    assert _read(html) == "One"
    assert "Sum" not in _read("<div hidden><details><summary>Sum</summary>x</details></div>")
    assert "Sum" not in _read("<details hidden><summary>Sum</summary>x</details>")


def test_a_formatting_element_inside_a_select_is_reconstructed() -> None:
    """Task 486, from the fuzz: browsers allow formatting elements in a select."""
    assert "TEXT" not in _read("<select><b hidden>x</select> TEXT")
    assert "TEXT" not in _read('<select hidden><a hidden href="/x">y</select> TEXT')
    assert _read("<a hidden href=#><select><a href=/y> TEXT</select> AFTER") == "AFTER"
