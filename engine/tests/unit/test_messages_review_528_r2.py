"""Regression tests for the round-2 findings of review 528 (task 611).

Each test failed on the r1 head (2d998a4d); the docstrings name the
finding. N1 and N3 are the code match, N2 the invisible-character gap,
and N4 the generic card and push wording.
"""

import asyncio
import unicodedata
from datetime import UTC, datetime, timedelta

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.messages import MESSAGES_BUNDLE_ID, MessagesTools
from maxd.agent.tools.registry import ToolResult
from maxd.approvals.presentation import approval_presentation
from maxd.approvals.summary import approval_summary, clean_label, target_details, visible_command
from maxd.messages.codes import (
    IncomingText,
    matching_codes,
    names_domain,
    names_page_host,
    registrable_domain,
)
from maxd.messages.logic import Recipient, Thread, text_refusal
from maxd.notify.payloads import approval_payload

_NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
_RUN = RunContext("review-528-r2-run", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _text(message: str) -> IncomingText:
    return IncomingText("Messages", "Service", _NOW - timedelta(minutes=1), message)


# --- N1: an IDN name must not match its ASCII tail --------------------------


@pytest.mark.parametrize(
    ("message", "tail"),
    [
        ("Doğrulama kodunuz 482913. @şirket.com.tr #482913", "irket.com.tr"),
        ("Ihr Code: 482913 für login.münchenbank.de", "nchenbank.de"),
        ("Your code 482913 for bänk.com", "nk.com"),
    ],
)
def test_an_idn_name_does_not_match_its_ascii_tail(message: str, tail: str) -> None:
    """Found in review 528 r2 (N1): the domain token had no left boundary
    against non-ASCII letters, so a text naming an IDN domain also named the
    registrable ASCII tail after the last non-ASCII letter."""
    assert registrable_domain(f"login.{tail}") == tail
    assert not names_domain(message, tail)
    assert not names_page_host(message, tail)
    assert matching_codes((_text(message),), _NOW, 10, tail) == ()


def test_a_whole_domain_token_still_matches() -> None:
    """Found in review 528 r2 (N1): the boundary check must not stop a text
    that names the domain as a whole token."""
    assert names_domain("Your code 482913 @mybank.com", "mybank.com")
    assert names_page_host("Your code 482913 @mybank.com", "mybank.com")
    assert matching_codes((_text("Your code 482913 @mybank.com"),), _NOW, 10, "mybank.com") != ()
    assert names_page_host("Your code 482913 for mybank.com.", "mybank.com")


def test_a_decomposed_idn_name_does_not_match_its_ascii_tail() -> None:
    """Found in review 528 r2 (N1): the boundary was a letter, and a
    decomposed umlaut is a letter plus a combining mark, so the mark sat
    between the letter and the tail and the tail matched again."""
    message = unicodedata.normalize("NFD", "Ihr Code: 482913 für login.münchenbank.de")
    assert "münchenbank" not in message  # the umlaut is two code points
    assert not names_domain(message, "nchenbank.de")
    assert matching_codes((_text(message),), _NOW, 10, "nchenbank.de") == ()


# --- N3: the match binds to the page host, not its registrable domain --------


def test_a_code_binds_to_the_page_host_not_its_registrable_domain() -> None:
    """Found in review 528 r2 (N3): a text naming accounts.google.com was
    handed to a user-content page on sites.google.com, because both share
    the registrable domain google.com."""
    text = "G-482913 is your code.\n\n@accounts.google.com #G-482913"
    assert names_page_host(text, "accounts.google.com")
    assert not names_page_host(text, "sites.google.com")
    # Naming a parent still serves its subdomain.
    assert names_page_host("Your code 482913 @mybank.com", "login.mybank.com")


class _Reader:
    def __init__(self, texts: tuple[IncomingText, ...]) -> None:
        self._texts = texts

    def incoming_since(self, since: datetime) -> tuple[IncomingText, ...]:
        return self._texts

    def threads(self, limit: int, per_thread: int) -> tuple[Thread, ...]:
        return ()

    def thread(self, chat_id: str, limit: int) -> Thread | None:
        return None


class _Sender:
    async def send(self, recipient: Recipient, text: str) -> None:
        raise AssertionError


class _Gate:
    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append(target)
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return True


def _code(host: str, message: str) -> tuple[ToolResult, list[ToolTarget]]:
    gate = _Gate()
    tools = MessagesTools(
        gate,
        _Reader((_text(message),)),
        _Sender(),  # pyright: ignore[reportArgumentType]
        page_host=lambda _run: _host(host),
        now=lambda: _NOW,
    )
    result = asyncio.run(tools.registry().call(_RUN, "one_time_code", {}))
    return result, gate.targets


async def _host(host: str) -> str:
    return host


def test_the_tool_withholds_a_code_from_a_user_content_host() -> None:
    """Found in review 528 r2 (N3): @accounts.google.com's code went to a
    page on sites.google.com, and the card named only google.com."""
    message = "G-482913 is your code.\n\n@accounts.google.com #G-482913"
    refused, _ = _code("sites.google.com", message)
    assert "482913" not in refused.text
    allowed, [target] = _code("accounts.google.com", message)
    assert allowed.text.startswith("Code G-482913 for accounts.google.com")
    # The card target is the full page host, never the registrable domain.
    assert target.name == "accounts.google.com"


class _MovingPage:
    def __init__(self, *hosts: str) -> None:
        self._hosts = list(hosts)

    async def __call__(self, _run: RunContext) -> str:
        return self._hosts.pop(0) if len(self._hosts) > 1 else self._hosts[0]


def test_a_tab_that_moved_under_the_same_domain_gets_no_code() -> None:
    """Found in review 528 r2 (N3): the re-check compared registrable
    domains, so a tab that moved from the named host to a user-content host
    on the same domain kept its code."""
    message = "G-482913 is your code.\n\n@accounts.google.com #G-482913"
    gate = _Gate()
    tools = MessagesTools(
        gate,
        _Reader((_text(message),)),
        _Sender(),  # pyright: ignore[reportArgumentType]
        page_host=_MovingPage("accounts.google.com", "sites.google.com"),
        now=lambda: _NOW,
    )
    result = asyncio.run(tools.registry().call(_RUN, "one_time_code", {}))
    assert result.is_error and "482913" not in result.text


# --- N2: variation selectors and default-ignorables --------------------------

_SMUGGLE = "".join(chr(0xE0100 + b) for b in b"PIN 4321 code 999111")


def test_variation_selectors_are_refused_before_the_gate() -> None:
    """Found in review 528 r2 (N2): variation selectors (Mn, default-ignorable)
    passed text_refusal and rode the card invisibly, encoding bytes."""
    assert text_refusal("On my way!" + _SMUGGLE) is not None
    assert text_refusal("On my way!") is None


@pytest.mark.parametrize(
    "char",
    ["\u034f", "\u115f", "\u1160", "\u17b4", "\u180b", "\u3164", "\ufe00", "\ufe0f", "\uffa0"],
)
def test_the_card_escapes_default_ignorables(char: str) -> None:
    """Found in review 528 r2 (N2): default-ignorable characters that are not
    in a C* category reached the card raw and invisible."""
    assert text_refusal(f"a{char}b") is None  # not refused, only escaped
    shown = visible_command(f"a{char}b")
    assert char not in shown
    assert f"\\u{ord(char):04x}" in shown


def test_the_card_shows_visible_text_and_escapes_a_hidden_payload() -> None:
    """Found in review 528 r2 (N2): "On my way!" plus variation selectors
    read as just "On my way!" while the recipient decoded the payload."""
    shown = visible_command("On my way!" + _SMUGGLE)
    assert shown.startswith("On my way!")
    assert all(char not in shown for char in _SMUGGLE)


_SMUGGLE_1990 = "".join(chr(0xE0100 + (byte % 0x10)) for byte in range(1_990))


def test_the_review_payload_is_refused_before_the_gate() -> None:
    """Found in review 528 r2 (N2): the reported payload — "On my way!" plus
    about 1,990 one-byte variation selectors — reached the recipient, whose
    device could decode roughly 1,990 bytes of hidden data."""
    gate = _Gate()
    tools = MessagesTools(gate, _Reader(()), _Sender(), now=lambda: _NOW)  # pyright: ignore[reportArgumentType]
    result = asyncio.run(
        tools.registry().call(
            _RUN, "messages_send", {"to": "+15551234567", "text": "On my way!" + _SMUGGLE_1990}
        )
    )
    assert result.is_error and "variation selectors" in result.text
    assert gate.targets == []


def test_the_card_spells_out_every_hidden_code_point_of_the_payload() -> None:
    """Found in review 528 r2 (N2): a ~1,990-byte payload hidden in variation
    selectors read as plain "On my way!" on the card, and the rows still fit
    the stored read-back."""
    text = "On my way!" + _SMUGGLE_1990
    card = approval_presentation(
        "messages_send",
        "send",
        ToolTarget("", "send", name="+15551234567", app_bundle_id=MESSAGES_BUNDLE_ID, text=text),
    )
    shown = "".join(row.value for row in card.details if row.label.startswith("Message"))
    assert shown.startswith("On my way!")
    assert not any(0xE0100 <= ord(char) <= 0xE01EF for char in shown)
    assert shown.count("\\u") == len(_SMUGGLE_1990)
    assert len(card.details) <= 64


#: Every Default_Ignorable_Code_Point range (Unicode 15.1), so the card
#: escapes the `C*` ones and the inkless `M*`/`Lo` ones alike.
_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
    (0xE0100, 0xE01EF),
)


def test_the_card_escapes_every_default_ignorable_code_point() -> None:
    """Found in review 528 r2 (N2): the card escaped only the `C*`
    categories, so every other default-ignorable code point showed raw."""
    for start, end in _IGNORABLE_RANGES:
        for code in range(start, end + 1):
            char = chr(code)
            assert char not in visible_command(char), hex(code)


# --- N4: specific card and push wording --------------------------------------


def test_read_cards_name_the_app_action_and_full_host() -> None:
    """Found in review 528 r2 (N4): the cards read Action: <tool> and the
    one_time_code card named only the registrable domain."""
    code_card = approval_presentation(
        "one_time_code",
        "desktop_control",
        ToolTarget("", "read", name="sites.google.com", app_bundle_id=MESSAGES_BUNDLE_ID),
    )
    assert code_card.title_key == "desktop_read_app"
    assert code_card.title_args.site == "sites.google.com"
    rows = {row.label: row.value for row in code_card.details}
    assert rows["Action"] == "read"
    assert rows["Site"] == "sites.google.com"
    assert rows["App"] == "Messages (com.apple.MobileSMS)"

    read_card = approval_presentation(
        "messages_read",
        "desktop_control",
        ToolTarget("", "read", app_bundle_id=MESSAGES_BUNDLE_ID),
    )
    assert read_card.title_key == "desktop_read_app"
    rows = {row.label: row.value for row in read_card.details}
    assert rows["Action"] == "read"
    assert "Site" not in rows


def test_the_read_summary_names_read_not_the_tool() -> None:
    """Found in review 528 r2 (N4): the push read Mac control: "one_time_code",
    name "google.com" instead of naming the action."""
    target = ToolTarget("", "read", name="sites.google.com", app_bundle_id=MESSAGES_BUNDLE_ID)
    summary = approval_summary("desktop_control", target_details(target))
    assert '"read"' in summary
    assert "sites.google.com" in summary
    assert "one_time_code" not in summary and "messages_read" not in summary


@pytest.mark.parametrize(
    ("message", "tail"),
    [
        ("Kodunuz 482913 ş-mybank.com", "mybank.com"),
        ("Kodunuz 482913 giriş-bank.com", "bank.com"),
        ("Kodunuz 482913 ş_mybank.com", "mybank.com"),
        ("Kodunuz 482913 ş\u200dmybank.com", "mybank.com"),
        ("Kodunuz 482913 mybank.com-ş", "mybank.com"),
        ("Your code 482913 @mybank.com.рф #482913", "mybank.com"),
        ("Your code 482913 @mybank.com。рф", "mybank.com"),
        ("Kodunuz 482913 ş\uff0dmybank.com", "mybank.com"),
        ("Kodunuz 482913 ş.mybank.com", "mybank.com"),
    ],
)
def test_a_joined_idn_name_does_not_match_its_ascii_tail(message: str, tail: str) -> None:
    """Found in review 528 r2 (N1): a hyphen, underscore or zero-width
    joiner between a non-ASCII letter and the ASCII tail freed the tail,
    so an IDN name still named a registrable ASCII domain."""
    assert not names_domain(message, tail)
    assert not names_page_host(message, tail)
    assert matching_codes((_text(message),), _NOW, 10, tail) == ()


def test_a_tab_that_moved_to_a_sibling_host_gets_no_code() -> None:
    """Found in review 528 r2 (N3): the re-check compared registrable
    domains, so a tab that moved from the approved host to a sibling
    kept a code whose message named the parent domain."""
    message = "Your code 482913 @google.com"
    gate = _Gate()
    tools = MessagesTools(
        gate,
        _Reader((_text(message),)),
        _Sender(),  # pyright: ignore[reportArgumentType]
        page_host=_MovingPage("accounts.google.com", "sites.google.com"),
        now=lambda: _NOW,
    )
    result = asyncio.run(tools.registry().call(_RUN, "one_time_code", {}))
    assert result.is_error and "482913" not in result.text


def test_the_card_escapes_blank_glyphs_and_labels_drop_ignorables() -> None:
    """Found in review 528 r2 (N2): blank glyphs paired with a space are
    a binary alphabet the card showed as blank rows, and clean_label
    kept default-ignorable characters raw in card labels."""
    for char in ("\u2800", "\ufffc", "\U00013441", "\U0001d159"):
        assert char not in visible_command(f"a{char}b")
    assert clean_label("a\ufe0f\u3164\U000e0100b", 100) == "ab"


def test_the_push_body_is_worded_from_the_title_kind() -> None:
    """Found in review 528 r2 (N4): the push body was the English summary
    with the raw bundle id; it now resolves on the phone (en + tr) from
    a body key naming the read, with the full host for a code."""
    code = approval_payload(
        "a1",
        "summary",
        "desktop_control_app",
        "run",
        None,
        ("desktop_control",),
        body_loc=("Max wants to read a code from Messages for %@.", ("sites.google.com",)),
    )
    aps = code["aps"]
    assert isinstance(aps, dict)
    assert aps["alert"] == {
        "title-loc-key": "Max is waiting for you",
        "body-loc-key": "Max wants to read a code from Messages for %@.",
        "body-loc-args": ["sites.google.com"],
    }
    read = approval_payload(
        "a2",
        "summary",
        "desktop_control_app",
        "run",
        None,
        ("desktop_control",),
        body_loc=("Max wants to read your Messages.", ()),
    )
    aps = read["aps"]
    assert isinstance(aps, dict)
    assert aps["alert"] == {
        "title-loc-key": "Max is waiting for you",
        "body-loc-key": "Max wants to read your Messages.",
    }
