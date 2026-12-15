"""Unit tests for the three tab readers' rendered results.

Each reader's body is a page's own words, so each leaves inside the same
untrusted fence as a look, with its own nonce.
"""

from typing import cast

from playwright.async_api import Response

from maxd.browser.view.readers import render_answer, render_calls, render_console, render_records
from maxd.browser.watch.console import ConsoleEntry
from maxd.browser.watch.network import Fetched

_URL = "https://shop.example/"
_NONCE = "abc123"


def _fenced(text: str) -> bool:
    return f'nonce="{_NONCE}"' in text and text.count(_NONCE) == 2


def test_an_empty_console_says_so_inside_the_fence() -> None:
    text = render_console(_URL, [], None, 10, _NONCE, lambda text: text)
    assert _fenced(text)
    assert "no console messages" in text
    assert _URL in text


def test_console_lines_are_fenced_newest_first() -> None:
    entries = [
        ConsoleEntry("log", "one", _URL, 1, False),
        ConsoleEntry("error", "two", _URL, 2, False),
    ]
    text = render_console(_URL, entries, None, 10, _NONCE, lambda text: text)
    assert _fenced(text)
    assert "# console: 2 line(s), newest first" in text
    assert text.index("two") < text.index("one")


def test_calls_name_the_tool_that_reads_one_answer() -> None:
    call = Fetched(
        0, "GET", f"{_URL}api/list", 200, "application/json", 12, 1.0, cast(Response, None)
    )
    text = render_calls(_URL, [call], "", 10, _NONCE, lambda text: text)
    assert _fenced(text)
    assert "browser_network with a number" in text
    assert "#0 GET 200 application/json 12 B" in text


def test_no_matching_call_says_so() -> None:
    assert "no XHR or fetch calls" in render_calls(
        _URL, [], "nothing", 10, _NONCE, lambda text: text
    )


def test_an_answer_is_labelled_with_its_number_and_size() -> None:
    text = render_answer(_URL, 3, '{"a":1}', _NONCE)
    assert _fenced(text)
    assert "# answer to call #3, 7 characters" in text


def test_records_are_counted_and_an_empty_read_says_so() -> None:
    assert "# 1 record(s), one JSON object a line" in render_records(_URL, [{"a": 1}], _NONCE)
    assert "no records" in render_records(_URL, [], _NONCE)
