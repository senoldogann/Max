"""A filled secret is redacted before a console line, dialog notice or tab is cut (task 639).

Found in the second review of PR #565: ``browser_console``, the dialog notices
and ``browser_tabs`` cut page text before the run's redaction ran, so a secret
across the cut no longer matched and its start reached the model.
"""

from collections import deque
from typing import cast

from playwright.async_api import ConsoleMessage

from maxd.browser.driver.page_events import dialog_notice
from maxd.browser.driver.run_tabs import RunTab
from maxd.browser.view.navigation import render_tabs
from maxd.browser.view.notices import render_notices
from maxd.browser.watch.console import SHOWN_CHARS, ConsoleEntry, console_lines, note_message
from maxd.vault.redaction import REDACTED, clip, keep_head, redact_text

_SECRET = "S3cr3t pass-word-abcdefghijklmn"
_URL = "https://shop.example/"


def _redact(text: str) -> str:
    return redact_text(text, (_SECRET,))


def _leaks(text: str) -> bool:
    return "S3cr3t" in text or "S3cr3t".casefold() in text.casefold()


class _Message:
    def __init__(self, text: str) -> None:
        self.type = "log"
        self.text = text
        self.location = {"url": "https://shop.example/app.js", "lineNumber": 3}


def test_a_console_line_is_redacted_before_it_is_cut() -> None:
    kept: deque[ConsoleEntry] = deque(maxlen=10)
    note_message(kept, cast(ConsoleMessage, _Message("a" * (SHOWN_CHARS - 20) + _SECRET)))
    line = console_lines(kept, None, 10, _redact)[0]
    assert not _leaks(line)
    assert REDACTED in line


def test_a_console_line_is_redacted_before_its_whitespace_is_collapsed() -> None:
    secret = "two  spaces\nand-a-line"
    kept: deque[ConsoleEntry] = deque(maxlen=10)
    note_message(kept, cast(ConsoleMessage, _Message(f"sent {secret} ok")))
    line = console_lines(kept, None, 10, lambda text: redact_text(text, (secret,)))[0]
    assert "spaces" not in line
    assert f"sent {REDACTED} ok" in line


def test_a_secret_split_by_the_kept_cut_is_not_shown() -> None:
    kept: deque[ConsoleEntry] = deque(maxlen=10)
    note_message(kept, cast(ConsoleMessage, _Message("a" + " " * 1990 + _SECRET)))
    line = console_lines(kept, None, 10, _redact)[0]
    assert not _leaks(line)


def test_a_console_script_address_is_redacted() -> None:
    entry = ConsoleEntry("log", "hi", "https://shop.example/x.js?k=" + _SECRET, 1, False)
    assert not _leaks(console_lines([entry], None, 10, _redact)[0])


def test_a_dialog_message_is_redacted_before_it_is_cut() -> None:
    notice = dialog_notice("alert", "b" * 285 + _SECRET, True)
    text = render_notices(_URL, (notice,), "n0nce", _redact)
    assert not _leaks(text)
    assert REDACTED in text
    assert "Max accepted it." in text


def test_a_tab_url_is_redacted_before_it_is_cut() -> None:
    form = "S3cr3t+pass-word-abcdefghijklmn"
    address = f"https://login.example/?{'q=' + 'x' * 250}&user=me&pass={form}"
    assert len(address) > 300
    tab = RunTab(1, address, "Login", "93.184.216.34", True)
    text = render_tabs((tab,), _URL, "n0nce", _redact)
    assert not _leaks(text)
    assert "&pass=" + REDACTED in text


def test_a_tab_title_is_cut_after_redaction() -> None:
    tab = RunTab(1, "https://a.example/", "t" * 190 + _SECRET, "93.184.216.34", True)
    text = render_tabs((tab,), _URL, "n0nce", _redact)
    assert not _leaks(text)
    assert REDACTED in text


def test_clip_redacts_then_flattens_then_cuts() -> None:
    assert clip("a\n\n b\tc", 20, str) == "a b c"
    assert clip("abcdef", 4, str) == "abc…"
    assert clip("x" * 10 + _SECRET, 15, _redact) == "x" * 10 + "[red…"


def test_a_secret_split_by_a_kept_cut_is_dropped_not_matched() -> None:
    assert _redact(keep_head("x " + _SECRET, 12)) == "…"
    kept = _redact(keep_head("y" * 200 + " " + _SECRET, 210))
    assert kept == "y" * 118 + "…"
    assert not _leaks(kept)
    assert _redact("…ijklmn and more") == "…ijklmn and more"
