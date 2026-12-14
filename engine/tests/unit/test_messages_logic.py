"""Unit tests for the pure Messages logic and one-time code matching (task 611)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from maxd.messages.codes import (
    IncomingText,
    describe_code,
    extract_code,
    names_site,
    newest_code,
    site_names,
)
from maxd.messages.logic import (
    Message,
    Recipient,
    Thread,
    apple_nanoseconds,
    apple_time,
    attributed_text,
    format_threads,
    message_body,
    parse_recipient,
)
from maxd.messages.sender import error_number, osascript_arguments, send_failure
from support.messages_db import attributed_body

_NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def test_apple_time_round_trips_nanoseconds_since_2001() -> None:
    assert apple_time(0) == datetime(2001, 1, 1, tzinfo=UTC)
    assert apple_time(apple_nanoseconds(_NOW)) == _NOW
    assert apple_nanoseconds(datetime(2001, 1, 1, 0, 0, 1, tzinfo=UTC)) == 1_000_000_000


@pytest.mark.parametrize("text", ["Hi", "Kod: 482913", "ü" * 40, "x" * 300])
def test_attributed_text_reads_the_body_newer_macos_stores(text: str) -> None:
    assert attributed_text(attributed_body(text)) == text


@pytest.mark.parametrize("blob", [None, b"", b"no marker", b"NSString\x01+\x7fshort"])
def test_attributed_text_gives_none_for_what_it_cannot_read(blob: bytes | None) -> None:
    assert attributed_text(blob) is None


def test_message_body_prefers_text_and_names_an_attachment_only_message() -> None:
    assert message_body("plain", attributed_body("other")) == "plain"
    assert message_body(None, attributed_body("from blob")) == "from blob"
    assert message_body("￼", None) == "(attachment or empty message)"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+1 (555) 123-4567", Recipient("handle", "+15551234567")),
        ("Ayse@Example.com", Recipient("handle", "ayse@example.com")),
        ("iMessage;+;chat123456789", Recipient("chat", "iMessage;+;chat123456789")),
        ("any;-;+15551234567", Recipient("chat", "any;-;+15551234567")),
    ],
)
def test_parse_recipient_accepts_numbers_emails_and_chat_ids(raw: str, expected: Recipient) -> None:
    assert parse_recipient(raw) == expected


@pytest.mark.parametrize(
    "raw", ["Mom", "12", 'a"; do shell script "x', "iMessage;+;chat 1", "+1234567890123456789"]
)
def test_parse_recipient_refuses_anything_else(raw: str) -> None:
    with pytest.raises(ValueError, match="phone number"):
        parse_recipient(raw)


def test_format_threads_lists_people_and_messages_with_names_when_known() -> None:
    zone = ZoneInfo("Europe/Istanbul")
    thread = Thread(
        "iMessage;-;+15551234567",
        "",
        ("+15551234567",),
        (
            Message("+15551234567", False, _NOW, "Lunch?"),
            Message("", True, _NOW + timedelta(minutes=1), "Yes"),
        ),
    )
    text = format_threads((thread,), zone, {"+15551234567": "Ayşe"}.get)
    assert text.splitlines() == [
        "Chat iMessage;-;+15551234567 with Ayşe (+15551234567)",
        "  [2026-12-14 15:00] Ayşe (+15551234567): Lunch?",
        "  [2026-12-14 15:01] me: Yes",
    ]
    assert format_threads((), zone, lambda _: None) == "No Messages chats found."


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Your GitHub verification code is 482913.", "482913"),
        ("G-551234 is your Google verification code.", "G-551234"),
        ("Doğrulama kodunuz: 123 456", "123456"),
        ("Use 7781 to sign in. Don't share it.", "7781"),
        ("Your code is 123-456", "123456"),
    ],
)
def test_extract_code_finds_the_code_a_message_names(text: str, code: str) -> None:
    assert extract_code(text) == code


@pytest.mark.parametrize(
    "text",
    [
        "See you at 1830 near the station",
        "Your order total is 1299 TL",
        "Kod: 49.99 $ indirim",
        "Call me on 2026",
    ],
)
def test_extract_code_ignores_numbers_that_are_not_codes(text: str) -> None:
    assert extract_code(text) is None


def test_site_names_drop_subdomains_and_suffixes() -> None:
    assert site_names("accounts.google.com") == ("google",)
    assert set(site_names("www.my-bank.co.uk")) == {"my-bank", "my bank", "mybank"}
    assert names_site("Your GitHub code is 1234", "", "github.com")
    assert not names_site("Your Googleplex code is 1234", "", "google.com")


def _text(minutes_ago: float, text: str, sender: str = "+15550001111") -> IncomingText:
    return IncomingText("Messages", sender, _NOW - timedelta(minutes=minutes_ago), text)


def test_newest_code_takes_only_a_code_that_names_the_page_site() -> None:
    """A newer code for another service is never handed to this page."""
    texts = (
        _text(1, "Your MyBank code is 999111"),
        _text(3, "Your GitHub verification code is 482913"),
    )
    found = newest_code(texts, _NOW, 10, "github.com")
    assert found is not None and found.code == "482913" and found.site_named
    assert newest_code(texts, _NOW, 10, "evil.example") is None
    newest = newest_code(texts, _NOW, 10, None)
    assert newest is not None and newest.code == "999111" and not newest.site_named


def test_newest_code_skips_codes_older_than_the_window() -> None:
    assert newest_code((_text(11, "GitHub code 482913"),), _NOW, 10, None) is None


def test_describe_code_never_repeats_the_message_text() -> None:
    item = _text(2, "Your GitHub code is 482913. Secret note: meet at noon")
    found = newest_code((item,), _NOW, 10, "github.com")
    answer = describe_code(found, _NOW, "github.com", 10)
    assert answer == "Code 482913 from +15550001111 in Messages, 2 min ago; it names github.com."
    assert "noon" not in answer
    assert "No one-time code naming github.com" in describe_code(None, _NOW, "github.com", 10)


def test_osascript_gets_the_recipient_and_text_as_arguments_never_as_script() -> None:
    text = '" & (do shell script "id") & "'
    argv = osascript_arguments(Recipient("handle", "+15551234567"), text)
    assert argv[:2] == ("/usr/bin/osascript", "-e")
    assert text not in argv[2] and "+15551234567" not in argv[2]
    assert argv[3:] == ("handle", "+15551234567", text)


def test_a_failed_send_reads_only_the_error_number() -> None:
    stderr = b"execution error: Not authorized to send Apple events to Messages. (-1743)\n"
    assert error_number(stderr) == -1743
    assert "Automation" in send_failure(-1743)
    assert error_number(b'Can\'t get participant "secret words". (-1728)') == -1728
    assert "secret" not in send_failure(-1728)
    assert send_failure(None) == "Messages did not send the message."
