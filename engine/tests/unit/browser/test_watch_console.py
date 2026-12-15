"""Unit tests for the tab console reader (ported from Dot's browser/console.py).

The reader is pure: a Playwright message is only read for its type, text and
location, so a small stand-in stands in for the real one and no browser runs.
"""

from collections import deque
from typing import cast

from playwright.async_api import ConsoleMessage
from playwright.async_api import Error as PlaywrightError

from maxd.browser.watch.console import (
    LEVELS,
    SHOWN_CHARS,
    ConsoleEntry,
    console_lines,
    note_message,
    note_page_error,
)
from maxd.vault.redaction import CLIP_MARK, keep_head, redact_text


def _shown(text: str) -> str:
    """The run's real redaction with nothing filled: it still ends a kept cut."""
    return redact_text(text, ())


class _Message:
    """A console message as Playwright hands it over."""

    def __init__(
        self, kind: str, text: str, url: str = "https://shop.example/app.js", line: int = 7
    ) -> None:
        self.type = kind
        self.text = text
        self.location: dict[str, object] = {"url": url, "lineNumber": line}


class _Error:
    """An uncaught error as Playwright hands it over."""

    def __init__(self, name: str, message: str) -> None:
        self.name = name
        self.message = message


def _kept(*messages: _Message) -> deque[ConsoleEntry]:
    kept: deque[ConsoleEntry] = deque(maxlen=100)
    for message in messages:
        note_message(kept, cast(ConsoleMessage, message))
    return kept


def test_a_type_that_is_no_level_is_a_log_line() -> None:
    kept = _kept(_Message("error", "boom"), _Message("table", "rows"))
    assert [entry.level for entry in kept] == ["error", "log"]
    assert "table" not in LEVELS


def test_one_message_is_kept_cut_and_shown_cut_shorter() -> None:
    long = "x" * 5000
    kept = _kept(_Message("log", long))
    assert kept[0].text == keep_head(long, 2000)
    assert kept[0].text.startswith("x" * 2000)
    assert _shown(kept[0].text) == "x" * 2000 + CLIP_MARK
    shown = console_lines(kept, None, 10, _shown)
    assert len(shown) == 1
    assert shown[0].startswith("log ")
    assert "maxcut" not in shown[0]
    assert len(shown[0]) < SHOWN_CHARS + 40


def test_lines_are_newest_first_and_stop_at_the_limit() -> None:
    kept = _kept(_Message("log", "one"), _Message("log", "two"), _Message("log", "three"))
    assert [
        line.split(" ", 1)[1].split(" (")[0] for line in console_lines(kept, None, 2, _shown)
    ] == [
        "three",
        "two",
    ]


def test_a_level_filters_the_lines() -> None:
    kept = _kept(_Message("log", "chatty"), _Message("error", "broken"))
    assert console_lines(kept, "error", 10, _shown) == [
        "error broken (https://shop.example/app.js:7)"
    ]
    assert console_lines(kept, "debug", 10, _shown) == []


def test_an_uncaught_error_is_marked_and_has_no_script_line() -> None:
    kept: deque[ConsoleEntry] = deque(maxlen=100)
    note_page_error(kept, cast(PlaywrightError, _Error("TypeError", "x is null")))
    assert kept[0].uncaught
    assert kept[0].level == "error"
    assert console_lines(kept, None, 10, _shown) == ["error uncaught TypeError: x is null"]


def test_a_value_that_names_a_secret_is_hidden_in_the_line() -> None:
    kept = _kept(_Message("log", "sent access_token=abc123 and bearer eyJhbGciOi"))
    line = console_lines(kept, None, 10, _shown)[0]
    assert "abc123" not in line
    assert "[hidden]" in line


def test_a_line_is_flattened_and_cut() -> None:
    kept = _kept(_Message("log", "a\n\n b\tc " + "x" * SHOWN_CHARS))
    line = console_lines(kept, None, 10, _shown)[0]
    assert line.startswith("log a b c x")
    assert "…" in line
