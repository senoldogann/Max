"""Unit tests for the tab's background call reader (ported from Dot's browser/network.py).

A call is read for its request's type and method and the answer's own facts,
so a stand-in response is enough and no browser runs.
"""

import asyncio
from collections import deque
from typing import cast

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Response

from maxd.browser.watch.network import (
    ANSWER_CHARS,
    CUT,
    CallGoneError,
    Fetched,
    answer_text,
    call_lines,
    note_response,
    read_answer,
)


def _same(text: str) -> str:
    return text


class _Request:
    def __init__(self, kind: str, method: str = "GET") -> None:
        self.resource_type = kind
        self.method = method


class _Response:
    """A Playwright response, as far as the reader looks at it."""

    def __init__(
        self,
        url: str,
        kind: str = "xhr",
        status: int = 200,
        content_type: str = "application/json",
        body: bytes = b"{}",
        fails: bool = False,
    ) -> None:
        self.url = url
        self.status = status
        self.request = _Request(kind)
        self.headers = {
            "content-type": f"{content_type}; charset=utf-8",
            "content-length": str(len(body)),
        }
        self._body = body
        self._fails = fails

    async def body(self) -> bytes:
        if self._fails:
            raise PlaywrightError("Target page, context or browser has been closed")
        return self._body


def _kept(*responses: _Response) -> deque[Fetched]:
    kept: deque[Fetched] = deque(maxlen=50)
    for response in responses:
        note_response(kept, cast(Response, response))
    return kept


def test_only_the_pages_own_xhr_and_fetch_calls_are_kept() -> None:
    kept = _kept(
        _Response("https://shop.example/app.js", kind="script"),
        _Response("https://shop.example/doc", kind="document"),
        _Response("https://shop.example/api/list", kind="xhr"),
        _Response("https://shop.example/api/feed", kind="fetch"),
    )
    assert [(call.url.rsplit("/", 1)[-1], call.content_type) for call in kept] == [
        ("list", "application/json"),
        ("feed", "application/json"),
    ]


def test_numbers_keep_rising_across_a_bounded_tab() -> None:
    kept = _kept(*[_Response(f"https://shop.example/{index}") for index in range(3)])
    assert [call.number for call in kept] == [0, 1, 2]


def test_a_listed_call_starts_with_its_number_and_hides_a_token() -> None:
    kept = _kept(
        _Response("https://shop.example/api/list?access_token=abc&page=2", body=b'{"a":1}')
    )
    (line,) = call_lines(kept, "", 10, _same)
    assert line.startswith("#0 GET 200 application/json 7 B ")
    assert "abc" not in line
    assert "access_token=[hidden]" in line
    assert "page=2" in line


def test_a_list_is_newest_first_bounded_and_filtered_on_what_is_shown() -> None:
    kept = _kept(
        _Response("https://shop.example/api/list"),
        _Response("https://shop.example/api/other"),
    )
    assert [line.split()[0] for line in call_lines(kept, "/api/", 10, _same)] == ["#1", "#0"]
    assert [line.split()[0] for line in call_lines(kept, "api/", 1, _same)] == ["#1"]
    assert call_lines(kept, "nothing", 10, _same) == []


def test_a_json_answer_is_written_compactly_with_its_secret_keys_hidden() -> None:
    answer = read_answer(
        ')]}\'\n{"items": [1, 2], "session_token": "abc", "url": "x?token=abc"}', _same
    )
    assert answer == '{"items":[1,2],"session_token":"[hidden]","url":"x?token=[hidden]"}'


def test_an_answer_of_json_lines_is_written_one_to_a_line() -> None:
    assert read_answer('{"a":1}\n{"b":2}\n', _same) == '{"a":1}\n{"b":2}'


def test_text_that_is_no_json_keeps_its_own_lines_with_secrets_hidden() -> None:
    assert read_answer("password: hunter2\nplain", _same) == "password: [hidden]\nplain"


def test_a_huge_answer_is_cut_and_says_so() -> None:
    answer = read_answer("y" * (ANSWER_CHARS + 100), _same)
    assert len(answer) <= ANSWER_CHARS + len(CUT) + 1
    assert answer.endswith(CUT)


def test_an_answer_the_page_let_go_of_names_the_remedy() -> None:
    kept = _kept(_Response("https://shop.example/api/list", body=b"{}", fails=True))

    async def run() -> None:
        with pytest.raises(CallGoneError, match="load the page again"):
            await answer_text(kept[0], _same)

    asyncio.run(run())


def test_an_answer_that_is_no_text_is_refused_with_its_type() -> None:
    kept = _kept(
        _Response(
            "https://shop.example/api/blob",
            content_type="application/octet-stream",
            body=b"\xff\xfe",
        )
    )

    async def run() -> None:
        with pytest.raises(CallGoneError, match="application/octet-stream"):
            await answer_text(kept[0], _same)

    asyncio.run(run())
