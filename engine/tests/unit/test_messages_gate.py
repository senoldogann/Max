"""An iMessage send goes through the real approval gate as a send (task 611).

Until conversation taint lands every chat counts as tainted, so a send asks
in every mode, Full Auto with Inherit included; a Block on Send refuses it
without a card. Reading Messages and one-time codes ask in every mode too
until taint lands (review 528 r1, M1), and a Mac control Block refuses
all three (L4).
"""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.messages import MESSAGES_BUNDLE_ID, MessagesTools
from maxd.approvals.broker import ApprovalAnswer, ApprovalBroker
from maxd.approvals.presentation import approval_presentation
from maxd.approvals.types import ApprovalRequest, ApprovalResolution
from maxd.messages.logic import Recipient
from maxd.messages.store import ChatDatabase
from maxd.schedules.models import ApprovalMode
from maxd.store.message_drafts import MessageDraftStore
from support.policy_fixture import PolicyFixture


class _Broker:
    """Answers every card with ``answer`` and keeps what it was asked."""

    def __init__(self, answer: ApprovalResolution) -> None:
        self.requests: list[ApprovalRequest] = []
        self.store = _Running()
        self._answer: ApprovalResolution = answer

    async def request(self, request: ApprovalRequest) -> ApprovalAnswer:
        self.requests.append(request)
        return ApprovalAnswer(self._answer)

    def take_cancelled_answer(self, run_id: str) -> ApprovalAnswer | None:
        return None

    def note_cancelled_answer(self, run_id: str, answer: ApprovalAnswer) -> None:
        pass


class _Running:
    database_path = Path("always-running.db")

    def is_running(self, run_id: str) -> bool:
        return True


class _Sender:
    def __init__(self) -> None:
        self.sent: list[tuple[Recipient, str]] = []

    async def send(self, recipient: Recipient, text: str) -> None:
        self.sent.append((recipient, text))


def _send(
    tmp_path: Path, mode: ApprovalMode, answer: ApprovalResolution, send_choice: str | None = None
) -> tuple[_Broker, _Sender, str]:
    async def run() -> tuple[_Broker, _Sender, str]:
        fixture = PolicyFixture(tmp_path, 3)
        if send_choice == "block":
            fixture.set_policy("send", "block")
        elif send_choice == "allow":
            # Loosening needs a device proof through the API; the test
            # writes the stored choice the proof would have committed.
            fixture.policy.initialize()
            with closing(sqlite3.connect(fixture.settings.database_path)) as db, db:
                db.execute("UPDATE permission_policy SET \"send\" = 'allow' WHERE id = 1")
        broker = _Broker(answer)
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        sender = _Sender()
        missing = tmp_path / "chat.db"
        tools = MessagesTools(gate, ChatDatabase(missing, missing), sender)
        result = await tools.registry().call(
            fixture.run(mode), "messages_send", {"to": "+15551234567", "text": "Running late"}
        )
        return broker, sender, result.text

    return asyncio.run(run())


def test_a_send_asks_in_full_auto(tmp_path: Path) -> None:
    broker, sender, _ = _send(tmp_path, "full_auto", "allowed")
    [request] = broker.requests
    assert request.tool == "messages_send"
    assert request.category == "send"
    assert sender.sent == [(Recipient("handle", "+15551234567"), "Running late")]


def test_a_send_asks_even_when_send_is_allowed(tmp_path: Path) -> None:
    """Allow cannot relax a send from a (possibly) tainted chat below Ask."""
    broker, sender, _ = _send(tmp_path, "full_auto", "allowed", "allow")
    assert len(broker.requests) == 1 and len(sender.sent) == 1


def test_a_denied_send_never_reaches_messages(tmp_path: Path) -> None:
    broker, sender, text = _send(tmp_path, "ask_risky", "denied")
    assert len(broker.requests) == 1
    assert sender.sent == []
    assert text.startswith("The owner did not approve this")


def test_a_block_on_send_refuses_without_a_card(tmp_path: Path) -> None:
    broker, sender, text = _send(tmp_path, "full_auto", "allowed", "block")
    assert broker.requests == [] and sender.sent == []
    assert text.startswith("Blocked by permissions: send.")


@pytest.mark.parametrize("tool", ["messages_read", "one_time_code"])
def test_a_read_asks_in_full_auto(tmp_path: Path, tool: str) -> None:
    """Found in review 528 r1 (M1): in Full Auto a read opened no card, so chat
    text or a code could leave through web_fetch with no card at all."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _Broker("denied")
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        decision = await gate.check(fixture.run("full_auto"), tool, ToolTarget("", tool))
        assert not decision.allowed
        [request] = broker.requests
        assert request.tool == tool

    asyncio.run(run())


def _draft_rows(database: Path) -> int:
    with closing(sqlite3.connect(database)) as db:
        row: tuple[int] = db.execute("SELECT COUNT(*) FROM message_drafts").fetchone()
    return row[0]


def test_a_draft_asks_in_full_auto_and_a_denied_draft_is_not_saved(tmp_path: Path) -> None:
    """Found in security review of PR 1016: no test ran message_draft through the
    real gate, so dropping it from the ask-until-taint set kept every test green."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        broker = _Broker("denied")
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        missing = tmp_path / "chat.db"
        tools = MessagesTools(
            gate,
            ChatDatabase(missing, missing),
            _Sender(),
            drafts=MessageDraftStore(fixture.settings.database_path),
        )
        result = await tools.registry().call(
            fixture.run("full_auto"), "message_draft", {"to": "+15551234567", "text": "hi"}
        )
        assert result.is_error
        [request] = broker.requests
        assert request.tool == "message_draft"
        assert _draft_rows(fixture.settings.database_path) == 0

    asyncio.run(run())


@pytest.mark.parametrize(
    "tool", ["messages_read", "one_time_code", "messages_send", "message_draft"]
)
def test_a_mac_control_block_refuses_messages(tmp_path: Path, tool: str) -> None:
    """Found in review 528 r1 (L4): the owner could not Block Messages at all."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("desktop_control", "block")
        broker = _Broker("allowed")
        gate = ApprovalGate(cast(ApprovalBroker, broker), fixture.tokens, fixture.policy)
        target = ToolTarget("", "send", name="+15551234567", text="hi")
        decision = await gate.check(fixture.run("full_auto"), tool, target)
        assert not decision.allowed and broker.requests == []
        assert "desktop_control" in decision.reason

    asyncio.run(run())


def test_the_card_shows_the_recipient_and_the_text_to_approve() -> None:
    target = ToolTarget(
        "", "send", name="+15551234567", app_bundle_id=MESSAGES_BUNDLE_ID, text="Running late"
    )
    card = approval_presentation("messages_send", "send", target)
    rows = {row.label: row.value for row in card.details}
    assert card.title_key == "desktop_control_app" and card.icon == "mail"
    assert card.title_args.app == "Messages" and card.title_args.control == "+15551234567"
    assert rows["To"] == "+15551234567"
    assert rows["Message"] == "Running late"
    assert rows["Category"] == "Send"
