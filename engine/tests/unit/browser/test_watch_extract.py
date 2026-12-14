"""Unit tests for the CSS record reader (ported from Dot's browser/extract.py).

The spec is built and checked in Python; the page side is a stand-in whose
``evaluate`` returns records or fails as a bad selector does. No browser runs.
"""

import asyncio
from typing import cast

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from maxd.browser.watch.extract import (
    HIDDEN,
    MAX_RECORDS,
    SECRET_SELECTOR,
    extract_records,
    field_spec,
    record_lines,
)
from maxd.json_types import JsonValue


class _Frame:
    def __init__(self, value: object) -> None:
        self.value = value
        self.specs: list[object] = []

    async def evaluate(self, script: str, spec: object) -> object:
        self.specs.append(spec)
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class _Page:
    def __init__(self, value: object) -> None:
        self.main_frame = _Frame(value)


def test_the_spec_never_reads_a_field_that_takes_a_secret() -> None:
    """A password, a one-time code and a card are the fields Max never types into
    either, so the reader refuses the same ones."""
    for selector in (
        'input[type="password" i]',
        'input[autocomplete~="one-time-code" i]',
        'input[autocomplete~="cc-number" i]',
        'input[autocomplete~="cc-csc" i]',
        'select[autocomplete~="cc-exp-month" i]',
    ):
        assert selector in SECRET_SELECTOR


def test_a_usable_spec_names_the_page_side_facts() -> None:
    spec = field_spec("li.result", {"title": "h3", "link": "a@href"}, 10)
    assert spec is not None
    assert spec["from"] == "li.result"
    assert spec["fields"] == {"title": "h3", "link": "a@href"}
    assert spec["hidden"] == HIDDEN
    assert spec["secret"] == SECRET_SELECTOR
    assert spec["limit"] == 10


def test_a_spec_is_capped_and_a_bad_one_is_refused() -> None:
    huge = field_spec("", {"title": "h3"}, MAX_RECORDS + 20)
    assert huge is not None
    assert huge["limit"] == MAX_RECORDS
    assert field_spec("", {}, 10) is None
    assert field_spec("", {"title": ""}, 10) is None
    assert field_spec("", {f"f{index}": "h3" for index in range(21)}, 10) is None
    assert field_spec("li." + "x" * 300, {"title": "h3"}, 10) is None
    assert field_spec("", {"title": "h3"}, 0) is None


def test_the_records_come_back_as_given_and_anything_else_is_no_record() -> None:
    async def run() -> None:
        found = await extract_records(
            cast(Page, _Page([{"title": "Shoes", "link": "https://shop.example/1"}])),
            cast(dict[str, JsonValue], field_spec("li", {"title": "h3"}, 5)),
        )
        assert found == [{"title": "Shoes", "link": "https://shop.example/1"}]
        assert (
            await extract_records(
                cast(Page, _Page("no")), cast(dict[str, JsonValue], field_spec("", {"t": "h3"}, 5))
            )
            == []
        )

    asyncio.run(run())


def test_a_selector_the_page_cannot_read_names_the_css_syntax() -> None:
    async def run() -> None:
        page = _Page(PlaywrightError("Unexpected token '>>'"))
        spec = cast(dict[str, JsonValue], field_spec("li>>", {"title": "h3"}, 5))
        with pytest.raises(ValueError, match="CSS selectors"):
            await extract_records(cast(Page, page), spec)

    asyncio.run(run())


def test_records_render_one_compact_json_line_each() -> None:
    assert record_lines([{"title": "Shoes", "price": None}]) == ['{"title":"Shoes","price":null}']
