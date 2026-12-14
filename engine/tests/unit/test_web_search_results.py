"""DuckDuckGo lite result pages read into hits (task 351)."""

from pathlib import Path

from maxd.web.search import (
    MAX_HITS,
    MAX_SNIPPET_CHARS,
    SearchHit,
    format_hits,
    is_challenge,
    lite_search_url,
    parse_lite_results,
    result_address,
)

#: Two rows in the shape of a real lite page (December 2026), then an ad whose
#: link is DuckDuckGo's own click tracker, then a row with a local address.
_PAGE = (Path(__file__).parents[1] / "fixtures" / "ddg_lite_results.html").read_text(
    encoding="utf-8"
)


def test_a_lite_page_reads_as_hits_in_order() -> None:
    assert parse_lite_results(_PAGE) == (
        SearchHit(
            "asyncio — Asynchronous I/O",
            "https://docs.python.org/3/library/asyncio.html",
            "asyncio is a library to write concurrent code & more.",
        ),
        SearchHit("Python's asyncio", "https://realpython.com/async-io-python/", ""),
    )


def test_ads_and_addresses_that_are_not_public_web_are_dropped() -> None:
    assert result_address("https://duckduckgo.com/y.js?ad_domain=shop.example") is None
    assert result_address("//duckduckgo.com/l/?uddg=javascript%3Aalert(1)") is None
    assert result_address("//duckduckgo.com/l/?rut=1") is None
    assert result_address("ftp://files.example/a") is None
    assert result_address("http://[::1") is None
    assert result_address("https://example.com/a?b=1") == "https://example.com/a?b=1"


def test_hits_and_snippets_are_capped() -> None:
    row = (
        "<a class='result-link' href='https://example.com/{n}'>Title {n}</a>"
        "<td class='result-snippet'>" + "word " * 200 + "</td>"
    )
    hits = parse_lite_results("".join(row.format(n=n) for n in range(MAX_HITS + 5)))
    assert len(hits) == MAX_HITS
    assert all(len(hit.snippet) <= MAX_SNIPPET_CHARS for hit in hits)
    assert hits[0].snippet.endswith("…")


def test_a_page_without_results_has_no_hits() -> None:
    assert parse_lite_results("<html><body>No results.</body></html>") == ()


def test_the_bot_check_page_is_told_apart_from_a_result_page() -> None:
    assert is_challenge('<script src="/dist/anomaly.js?sv=html"></script>')
    assert not is_challenge(_PAGE)


def test_the_query_is_encoded_into_the_lite_address() -> None:
    assert lite_search_url("a&b c") == "https://lite.duckduckgo.com/lite/?q=a%26b+c"


def test_hits_format_as_a_numbered_list() -> None:
    text = format_hits(
        (SearchHit("One", "https://one.example/", "First."), SearchHit("Two", "https://two/", ""))
    )
    assert text == "1. One\n   https://one.example/\n   First.\n\n2. Two\n   https://two/"
