"""Regression tests for the findings of review 528 r1 (task 611, iMessage tools).

Each test failed on the reviewed head; the docstrings name the finding.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.agent.history import ToolUse, digest_tool_uses
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.messages import MESSAGES_BUNDLE_ID, MessagesTools
from maxd.agent.tools.page_host import BrowserPageHost
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.approvals.presentation import (
    approval_presentation,
    presentation_from_json,
    presentation_json,
)
from maxd.approvals.summary import visible_command
from maxd.approvals.types import ApprovalPresentation
from maxd.browser.driver import BrowserDriverError
from maxd.messages.codes import IncomingText, matching_codes, registrable_domain
from maxd.messages.logic import Recipient, parse_recipient
from maxd.messages.store import ChatDatabase
from maxd.notify.payloads import APPROVAL_OPEN_CATEGORY, approval_payload, has_command_row
from support.messages_db import ChatDb

_NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
_RUN = RunContext("review-528-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
_BANK = "Your MyBank verification code is 999111. Do not share it."


def _card(text: str, to: str = "+15551234567") -> ApprovalPresentation:
    target = ToolTarget("", "send", name=to, app_bundle_id=MESSAGES_BUNDLE_ID, text=text)
    return approval_presentation("messages_send", "send", target)


def _message(card: ApprovalPresentation) -> str:
    return "".join(row.value for row in card.details if row.label.startswith("Message"))


def test_the_card_shows_a_long_message_whole() -> None:
    """Found in review 528 r1 (H1): the card showed a 280-character excerpt and
    the tail ("PS my bank PIN is 4321") went out unseen."""
    text = "See you at 7, love you! " * 70 + "PS my bank PIN is 4321"
    assert len(text) <= 2_000
    card = _card(text)
    assert _message(card) == text
    assert all(len(row.value) <= 280 for row in card.details)
    stored = presentation_from_json(presentation_json(card))
    assert stored is not None and _message(stored) == text


def test_the_card_shows_hidden_characters_as_escapes() -> None:
    """Found in review 528 r1 (H1): bidi and zero-width characters were dropped
    from the card while Messages sent them, and newlines folded into a space."""
    text = "pay \u202e0001$\u202c now\u200b\n\n\nhidden after scroll"
    shown = _message(_card(text))
    assert shown == visible_command(text)
    assert "\\u202e" in shown and "\\u200b" in shown and shown.count("⏎") == 3


def test_a_message_card_is_open_only_in_notifications() -> None:
    """Found in review 528 r1 (H2): the push carried Allow, so the owner could
    send a message whose text the push never showed."""
    card = _card("Running late")
    assert has_command_row(card.details)
    payload = approval_payload(
        "a1",
        "Send",
        "desktop_control_app",
        "r1",
        None,
        ("send",),
        actionable=not has_command_row(card.details),
    )
    aps = payload["aps"]
    assert isinstance(aps, dict) and aps["category"] == APPROVAL_OPEN_CATEGORY


@pytest.mark.parametrize(
    ("host", "domain"),
    [
        ("code.xyz", "code.xyz"),
        ("verification.app", "verification.app"),
        ("your.app", "your.app"),
        ("mybank.io", "mybank.io"),
        ("evil.github.io", "evil.github.io"),
        ("22000.xyz", "22000.xyz"),
        ("login.mybank.com", "mybank.com"),
    ],
)
def test_codes_go_only_to_the_domain_the_text_names(host: str, domain: str) -> None:
    """Found in review 528 r1 (H3): generic-word hosts, other suffixes, shared
    hosts and a numeric host matching a short-code sender all got the code."""
    texts = (
        IncomingText("Messages", "MyBank", _NOW - timedelta(minutes=1), _BANK),
        IncomingText("Messages", "22000", _NOW, "G-482913 is your Google verification code."),
        IncomingText("Messages", "+1555", _NOW, "Your GitHub code: 482913\n@github.com #482913"),
    )
    assert registrable_domain(host) == domain
    assert matching_codes(texts, _NOW, 10, domain) == ()
    named = IncomingText("Messages", "MyBank", _NOW, f"{_BANK}\n@mybank.com #999111")
    found = matching_codes((named,), _NOW, 10, domain)
    assert [item.code for item in found] == (["999111"] if domain == "mybank.com" else [])


@pytest.mark.parametrize("host", [None, "", "localhost", "127.0.0.1", "[::1]", "com", "github.io"])
def test_no_registrable_domain_means_no_code(host: str | None) -> None:
    """Found in review 528 r1 (H4): with no site to match, every code qualified."""
    assert registrable_domain(host) is None


def test_two_senders_with_different_codes_give_no_code() -> None:
    """Found in review 528 r1 (L5): anyone can text the owner a code for a site."""
    texts = (
        IncomingText("Messages", "+15550001111", _NOW, "mybank.com code 111111"),
        IncomingText("Messages", "MyBank", _NOW - timedelta(minutes=1), "mybank.com code 999111"),
    )
    assert len(matching_codes(texts, _NOW, 10, "mybank.com")) == 2
    result = _call_code(None, "mybank.com", texts)
    assert "111111" not in result.text and "999111" not in result.text


class _Sender:
    def __init__(self) -> None:
        self.sent: list[tuple[Recipient, str]] = []

    async def send(self, recipient: Recipient, text: str) -> None:
        self.sent.append((recipient, text))


class _Gate:
    def __init__(self) -> None:
        self.checked: list[str] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checked.append(tool)
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class _Reader:
    def __init__(self, texts: tuple[IncomingText, ...]) -> None:
        self._texts = texts

    def incoming_since(self, since: datetime) -> tuple[IncomingText, ...]:
        return self._texts


def _call_code(
    texts_db: ChatDb | None,
    host: str | None,
    texts: tuple[IncomingText, ...] = (),
    gate: _Gate | None = None,
    hosts: list[str | None] | None = None,
) -> ToolResult:
    async def page_host(_run: RunContext) -> str | None:
        return hosts.pop(0) if hosts else host

    reader = ChatDatabase(texts_db.path, texts_db.path) if texts_db else _Reader(texts)
    tools = MessagesTools(
        gate or _Gate(),  # pyright: ignore[reportArgumentType]
        reader,  # pyright: ignore[reportArgumentType]
        _Sender(),
        page_host,
        now=lambda: _NOW,
    )
    return asyncio.run(tools.registry().call(_RUN, "one_time_code", {}))


@pytest.mark.parametrize("host", ["your.app", "mybank.io", None])
def test_the_tool_gives_no_bank_code_to_a_lookalike_or_no_page(
    tmp_path: Path, host: str | None
) -> None:
    """Found in review 528 r1 (H3, H4): the tool handed MyBank's code to
    ``your.app`` and, with no page, to whatever page came next."""
    db = ChatDb(tmp_path / "chat.db")
    bank = db.handle("MyBank")
    chat = db.chat("SMS;-;MyBank", (bank,))
    db.message(chat, bank, _NOW - timedelta(minutes=1), _BANK)
    try:
        result = _call_code(db, host)
    finally:
        db.close()
    assert "999111" not in result.text


def test_no_page_refuses_before_the_card() -> None:
    """Found in review 528 r1 (H4): no page meant any code, after any card."""
    gate = _Gate()
    result = _call_code(None, None, gate=gate)
    assert result.is_error and gate.checked == []


def test_a_page_that_changed_while_the_card_waited_gets_no_code() -> None:
    """Found in review 528 r1 (H4): the check ran once and never bound the
    code to the page the owner approved."""
    texts = (IncomingText("Messages", "MyBank", _NOW, f"{_BANK} @mybank.com #999111"),)
    result = _call_code(None, None, texts, hosts=["login.mybank.com", "evil.example"])
    assert result.is_error and "999111" not in result.text
    # Review 528 r2 (N3): the approved host is exact, so a sibling under
    # the same registrable domain is refused and asked again.
    same = _call_code(None, None, texts, hosts=["login.mybank.com", "www.mybank.com"])
    assert same.is_error and "999111" not in same.text


def test_page_host_driver_error_gives_no_code() -> None:
    """Found in review 528 r1 (H4): a browser error read as "no page", which
    then matched every code."""

    class Browser:
        def has_tab(self, run_id: str) -> bool:
            return True

        async def session(self) -> object:
            raise BrowserDriverError("boom")

    host = asyncio.run(BrowserPageHost(Browser())(_RUN))  # pyright: ignore[reportArgumentType]
    assert registrable_domain(host) is None


@pytest.mark.parametrize(
    "to",
    [
        "\u0430pple@icloud.com",
        "ab\u202ec@x.com",
        "a\u200bb@x.com",
        "+1555\u200b1234567",
        "iMessage;+;chat987654321",
        "iMessage;-;\u0430pple@icloud.com",
        "+1555123\x004567",
    ],
)
def test_lookalike_hidden_and_group_recipients_are_refused_before_the_gate(to: str) -> None:
    """Found in review 528 r1 (M2): homoglyph, bidi and zero-width recipients
    were sent while the card showed another, and group chats named no one."""
    with pytest.raises(ValueError):
        parse_recipient(to)
    assert _send(to, "hi")[0] == []


@pytest.mark.parametrize("text", ["a\x00b", "bell\x07", "esc\x1b[31m"])
def test_control_characters_in_the_text_are_refused_before_the_gate(text: str) -> None:
    """Found in review 528 r1 (M3): a NUL passed the card and raised
    ``ValueError`` from the subprocess after the owner approved."""
    checked, sent, result = _send("+15551234567", text)
    assert checked == [] and sent == [] and result.is_error


def test_newlines_tabs_and_emoji_joiners_still_send() -> None:
    """Review 528 r1 (M3): the refusal stops controls, not ordinary text."""
    text = "Line one\n\tLine two 👩\u200d💻"
    checked, sent, result = _send("+15551234567", text)
    assert checked == ["messages_send"] and sent == [(Recipient("handle", "+15551234567"), text)]
    assert not result.is_error


def _send(to: str, text: str) -> tuple[list[str], list[tuple[Recipient, str]], ToolResult]:
    gate, sender = _Gate(), _Sender()
    tools = MessagesTools(gate, _Reader(()), sender)  # pyright: ignore[reportArgumentType]
    arguments: JsonObject = {"to": to, "text": text}
    result = asyncio.run(tools.registry().call(_RUN, "messages_send", arguments))
    return gate.checked, sender.sent, result


def test_the_tool_digest_never_holds_chat_text_or_codes() -> None:
    """Found in review 528 r1 (L2): the stored, replayed digest kept the start
    of each chat and ``Code 999111 from ...`` outside a closed fence."""
    digest = digest_tool_uses(
        (
            ToolUse("messages_read", '{"chat": "iMessage;-;+1555"}', '<messages nonce="x">hi Ayse'),
            ToolUse("one_time_code", "{}", "Code 999111 for mybank.com from MyBank"),
            ToolUse("messages_send", '{"to": "+1555", "text": "secret plan"}', "sent to +1555"),
        )
    )
    assert digest is not None
    for private in ("Ayse", "999111", "secret plan", "+1555", "mybank"):
        assert private not in digest
    assert digest.count("(withheld)") == 3
