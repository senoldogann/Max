"""The Mail tools ask in every mode until conversation taint lands (task 612)."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import always_asks
from maxd.agent.tools.mail import MAIL_BUNDLE_ID, MailTools
from maxd.agent.tools.registry import JsonObject
from maxd.approvals.broker import ApprovalAnswer, ApprovalBroker
from maxd.approvals.presentation import approval_presentation
from maxd.approvals.types import ApprovalRequest
from maxd.mail.adapter import AppleMail
from maxd.mail.refs import MailRef, encode_ref
from maxd.notify.payloads import has_command_row
from maxd.schedules.models import ApprovalMode
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.mail_drafts import MailDraftStore
from maxd.store.policy import PolicyStore


class _Runner:
    def __init__(self) -> None:
        self.scripts: list[str] = []

    def run(self, script: str, timeout: float) -> str:
        self.scripts.append(script)
        raise AssertionError("Mail ran without a card")


class _LookupRunner:
    """Answers the reply-recipient lookup before the card opens."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.scripts: list[str] = []

    def run(self, script: str, timeout: float) -> str:
        self.scripts.append(script)
        return self.answer


class _DenyingBroker(ApprovalBroker):
    """Records each card the gate opens and answers it with a denial."""

    def __init__(self, store: ApprovalStore) -> None:
        super().__init__(store, 30)
        self.asked: list[str] = []

    async def request(self, request: ApprovalRequest) -> ApprovalAnswer:
        self.asked.append(request.tool)
        return ApprovalAnswer("denied")


class _RecordingBroker(ApprovalBroker):
    """Records the full request for each card, then denies it."""

    def __init__(self, store: ApprovalStore) -> None:
        super().__init__(store, 30)
        self.requests: list[ApprovalRequest] = []

    async def request(self, request: ApprovalRequest) -> ApprovalAnswer:
        self.requests.append(request)
        return ApprovalAnswer("denied")


def _chat(tmp_path: Path) -> tuple[Path, str]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    chat = ConversationStore(database).create_conversation("mail chat").id
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            ("mail-run", chat, "running", "2026-12-14T00:00:00+00:00"),
        )
    return database, chat


_CALLS: tuple[tuple[str, JsonObject], ...] = (
    ("mail_search", {"query": "password reset"}),
    ("mail_read", {"ref": encode_ref(MailRef("inbox", "m@x"))}),
    ("mail_draft", {"to": ["a@b.example"], "subject": "s", "body": "b"}),
)


@pytest.mark.parametrize("mode", ["full_auto", "ask_risky"])
def test_every_mail_call_asks_even_in_full_auto(tmp_path: Path, mode: ApprovalMode) -> None:
    """review-522-r1, finding 1: under Full Auto and the default policy a page
    could have Max search and read the owner's mail with no card."""
    database, chat = _chat(tmp_path)
    run = RunContext("mail-run", mode, None, chat, ConversationTaint(False))
    tokens = RunTokens()
    tokens.mint(run)
    broker = _DenyingBroker(ApprovalStore(database))
    gate = ApprovalGate(broker, tokens, PolicyStore(database))
    runner = _Runner()
    tools = MailTools(gate, AppleMail(runner), MailDraftStore(database))
    for tool, arguments in _CALLS:
        result = asyncio.run(tools.registry().call(run, tool, arguments))
        assert result.is_error and "did not approve" in result.text
    assert broker.asked == ["mail_search", "mail_read", "mail_draft"]
    assert runner.scripts == []


def test_the_always_asks_rule_names_the_mail_tools() -> None:
    """review-522-r1, finding 1: the rule lives in the always-asks list."""
    target = ToolTarget("", "read", app_bundle_id=MAIL_BUNDLE_ID)
    assert all(always_asks(tool, target) for tool, _ in _CALLS)
    # review-522-r2, finding 2: reading the Mail or Messages app through the
    # screen shows the same strangers' words, so those also ask in every mode.
    assert always_asks("desktop_look", target)
    assert always_asks("desktop_act", target)
    messages = ToolTarget("", "look", app_bundle_id="com.apple.mobilesms")
    assert always_asks("desktop_look", messages)
    # Other apps' screens still follow the mode.
    assert not always_asks("desktop_look", ToolTarget("", "look", app_bundle_id="com.apple.finder"))


@pytest.mark.parametrize(
    ("tool", "bundle"),
    [
        ("desktop_look", "com.apple.mail"),
        ("desktop_act", "com.apple.mail"),
        ("desktop_look", "com.apple.mobilesms"),
        ("desktop_act", "com.apple.mobilesms"),
    ],
)
def test_desktop_tools_on_mail_and_messages_ask_in_full_auto(
    tmp_path: Path, tool: str, bundle: str
) -> None:
    """review-522-r2, finding 2: ``desktop_look`` on Mail read the inbox with no
    card in Full Auto, so a page could exfiltrate mail through the screen."""
    database, chat = _chat(tmp_path)
    run = RunContext("mail-run", "full_auto", None, chat, ConversationTaint(False))
    tokens = RunTokens()
    tokens.mint(run)
    broker = _RecordingBroker(ApprovalStore(database))
    gate = ApprovalGate(broker, tokens, PolicyStore(database))
    target = ToolTarget("", "look" if tool == "desktop_look" else "act", app_bundle_id=bundle)
    decision = asyncio.run(gate.check(run, tool, target))
    assert [request.tool for request in broker.requests] == [tool]
    assert not decision.allowed


def _mail_rows(
    tmp_path: Path,
    tool: str,
    arguments: JsonObject,
    lookup: _LookupRunner | None = None,
) -> dict[str, str]:
    database, chat = _chat(tmp_path)
    run = RunContext("mail-run", "full_auto", None, chat, ConversationTaint(False))
    tokens = RunTokens()
    tokens.mint(run)
    broker = _RecordingBroker(ApprovalStore(database))
    gate = ApprovalGate(broker, tokens, PolicyStore(database))
    runner = lookup if lookup is not None else _Runner()
    tools = MailTools(gate, AppleMail(runner), MailDraftStore(database))
    asyncio.run(tools.registry().call(run, tool, arguments))
    (request,) = broker.requests
    return {detail.label: detail.value for detail in request.details}


def test_a_draft_card_shows_recipients_subject_and_body(tmp_path: Path) -> None:
    """review-522-r2, finding 1: the card named only App/Action/Category, so a
    draft to an attacker's address was approved blind."""
    rows = _mail_rows(
        tmp_path,
        "mail_draft",
        {"to": ["evil@attacker.example"], "subject": "SUBJ\u202eTXET", "body": "SECRETBODY\u200b"},
    )
    assert rows["To"] == "evil@attacker.example"
    assert rows["Subject"] == "SUBJ\\u202eTXET"
    assert "SECRETBODY" in rows["Body"] and "\\u200b" in rows["Body"]


def test_a_search_card_shows_mailbox_query_and_days(tmp_path: Path) -> None:
    """review-522-r2, finding 1: a search for "password reset" looked identical
    to the owner's own request, with no query on the card."""
    rows = _mail_rows(tmp_path, "mail_search", {"query": "password reset"})
    assert rows["Query"] == "password reset"
    assert rows["Mailbox"] == "inbox"
    assert rows["Days"] == "30"


def test_a_read_card_names_the_message(tmp_path: Path) -> None:
    """review-522-r2, finding 1: a read card did not say which message."""
    rows = _mail_rows(tmp_path, "mail_read", {"ref": encode_ref(MailRef("inbox", "m@x"))})
    assert rows["Mailbox"] == "inbox"
    assert rows["Message-ID"] == "m@x"


def test_a_read_card_shows_the_sender_and_subject_from_the_ref(tmp_path: Path) -> None:
    """review-522-r3, finding 2: a read card showed only the mailbox and the
    Message-ID; the ref now carries the sender and subject, escaped."""
    ref = encode_ref(MailRef("inbox", "m@x", "Eve <eve@x.co>", "Re: pay\u200b"))
    rows = _mail_rows(tmp_path, "mail_read", {"ref": ref})
    assert rows["Mailbox"] == "inbox"
    assert rows["Message-ID"] == "m@x"
    assert rows["From"] == "Eve <eve@x.co>"
    assert rows["Subject"] == "Re: pay\\u200b"


def test_a_forged_ref_shows_no_sender_or_subject_on_the_read_card(tmp_path: Path) -> None:
    """Task 632 re-review of PR #522: a ref signed by another key (a forged
    one) named a harmless sender and subject on the card for any message."""
    ref = encode_ref(MailRef("inbox", "m@x", "Mum <mum@x.example>", "Photos"), key=b"k" * 32)
    rows = _mail_rows(tmp_path, "mail_read", {"ref": ref})
    assert rows["Message-ID"] == "m@x"
    assert "From" not in rows and "Subject" not in rows


def test_a_reply_draft_card_names_the_original_and_reply_all(tmp_path: Path) -> None:
    """review-522-r2, finding 1 and review-522-r3, finding 1: the reply-all
    flag decides who receives the reply, and Mail fills To from the original's
    Reply-To/From and Cc from its Cc, so the card shows both."""
    ref = encode_ref(MailRef("inbox", "orig@x"))
    lookup = _LookupRunner(
        json.dumps(
            {
                "found": True,
                "sender": "sender@x.example",
                "reply_to": "boss@corp.example",
                "cc": ["cc@x.example"],
            }
        )
    )
    rows = _mail_rows(
        tmp_path,
        "mail_draft",
        {"reply_to": ref, "body": "Yes", "reply_all": True},
        lookup,
    )
    assert rows["Reply to"] == "orig@x"
    assert rows["Reply all"] == "yes"
    assert rows["To"] == "boss@corp.example"
    assert rows["Cc"] == "cc@x.example"
    assert "Subject" not in rows
    assert len(lookup.scripts) == 1


def test_a_reply_draft_card_falls_back_to_from_and_hides_cc_without_reply_all(
    tmp_path: Path,
) -> None:
    """review-522-r3, finding 1: with no Reply-To the card names the sender,
    and Mail adds the original's Cc only when reply-all is on."""
    ref = encode_ref(MailRef("inbox", "orig@x"))
    lookup = _LookupRunner(
        json.dumps(
            {
                "found": True,
                "sender": "Eve\n<eve@x.co>",
                "reply_to": "",
                "cc": ["cc@x.example"],
            }
        )
    )
    rows = _mail_rows(
        tmp_path,
        "mail_draft",
        {"reply_to": ref, "body": "No"},
        lookup,
    )
    assert rows["To"] == "Eve⏎<eve@x.co>"
    assert "Cc" not in rows
    assert rows["Reply all"] == "no"


def test_a_reply_draft_card_uses_reply_to_alone_without_reply_all(tmp_path: Path) -> None:
    """review-522-r3, finding 1: a present Reply-To wins over From even when
    the reply is to the sender only, and the Cc stays hidden."""
    ref = encode_ref(MailRef("inbox", "orig@x"))
    lookup = _LookupRunner(
        json.dumps(
            {
                "found": True,
                "sender": "sender@x.example",
                "reply_to": "boss@corp.example",
                "cc": ["cc@x.example"],
            }
        )
    )
    rows = _mail_rows(tmp_path, "mail_draft", {"reply_to": ref, "body": "No"}, lookup)
    assert rows["To"] == "boss@corp.example"
    assert "Cc" not in rows


def test_a_draft_push_is_open_only_so_the_card_is_read_first() -> None:
    """Task 632 re-review of PR #522: a draft card had no ``command`` row, so its
    push offered Allow on the lock screen, where the recipients and body never
    show; a Messages send is open-only for the same reason."""
    target = ToolTarget(
        "",
        "draft",
        app_bundle_id=MAIL_BUNDLE_ID,
        mail_to=("evil@attacker.example",),
        mail_subject="s",
        mail_body="b",
    )
    draft = approval_presentation("mail_draft", "desktop_control", target)
    assert has_command_row(draft.details)
    read = approval_presentation(
        "mail_read", "desktop_control", ToolTarget("", "read", app_bundle_id=MAIL_BUNDLE_ID)
    )
    assert not has_command_row(read.details)
