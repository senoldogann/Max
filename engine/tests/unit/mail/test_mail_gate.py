"""The Mail tools ask in every mode until conversation taint lands (task 612)."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import always_asks
from maxd.agent.tools.mail import MAIL_BUNDLE_ID, MailTools
from maxd.agent.tools.registry import JsonObject
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import ApprovalOpenRefusal, ApprovalRequest, ApprovalResolution
from maxd.mail.adapter import AppleMail
from maxd.mail.refs import MailRef, encode_ref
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


class _DenyingBroker(ApprovalBroker):
    """Records each card the gate opens and answers it with a denial."""

    def __init__(self, store: ApprovalStore) -> None:
        super().__init__(store, 30)
        self.asked: list[str] = []

    async def request(self, request: ApprovalRequest) -> ApprovalResolution | ApprovalOpenRefusal:
        self.asked.append(request.tool)
        return "denied"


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
    run = RunContext("mail-run", mode, None, chat)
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
    assert not always_asks("desktop_look", target)
