"""Message drafts (task 866): store, card item and the message_draft tool."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.messages import MAX_SEND_CHARS, MessagesTools
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.messages.logic import Recipient
from maxd.messages.store import ChatDatabase
from maxd.rich_items import MESSAGE_DRAFT_TEXT, MessageDraftItem, decode_items, message_draft_item
from maxd.store import ConversationStore, initialize_database
from maxd.store.message_drafts import MessageDraftStore
from support.gates import FullAutoGate

_RUN_ID = "message-draft-run"


def _run(chat: str) -> RunContext:
    return RunContext(_RUN_ID, "full_auto", None, chat, ConversationTaint(False))


class _Sender:
    def __init__(self) -> None:
        self.sent: list[tuple[Recipient, str]] = []

    async def send(self, recipient: Recipient, text: str) -> None:
        self.sent.append((recipient, text))


class _RefusingGate:
    def __init__(self) -> None:
        self.checked: list[str] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.checked.append(tool)
        return GateDecision(False, "Blocked by permissions: desktop_control.")


def _store(tmp_path: Path) -> tuple[Path, MessageDraftStore, str]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    conversation = ConversationStore(database).create_conversation("messages chat")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (_RUN_ID, conversation.id, "running", "2026-12-16T00:00:00+00:00"),
        )
    return database, MessageDraftStore(database), conversation.id


def _tools(
    database: Path, sender: _Sender | None = None, gate: object = None
) -> tuple[MessagesTools, MessageDraftStore]:
    store = MessageDraftStore(database)
    missing = database.parent / "chat.db"
    return (
        MessagesTools(
            gate if gate is not None else FullAutoGate(),  # pyright: ignore[reportArgumentType]
            ChatDatabase(missing, missing),
            sender or _Sender(),
            drafts=store,
        ),
        store,
    )


def _call(tools: MessagesTools, tool: str, arguments: JsonObject, run: RunContext) -> ToolResult:
    return asyncio.run(tools.registry().call(run, tool, arguments))


def test_a_draft_is_saved_recorded_and_shown_as_a_card(tmp_path: Path) -> None:
    database, store, chat = _store(tmp_path)
    sender = _Sender()
    tools, _ = _tools(database, sender)
    run = _run(chat)
    result = _call(tools, "message_draft", {"to": "+15551234567", "text": "On my way"}, run)
    assert not result.is_error, result.text
    assert result.text == MESSAGE_DRAFT_TEXT and "not sent" in result.text
    [card] = run.activity.items()
    assert isinstance(card, MessageDraftItem)
    assert (card.to, card.preview, card.fallback) == (
        ["+15551234567"],
        "On my way",
        MESSAGE_DRAFT_TEXT,
    )
    draft = store.get(card.id)
    assert draft is not None
    assert (draft.conversation_id, draft.recipient, draft.text) == (
        chat,
        "+15551234567",
        "On my way",
    )
    assert draft.status == "pending" and sender.sent == []


def test_draft_shapes_are_checked_before_storage_is_touched(tmp_path: Path) -> None:
    database, store, chat = _store(tmp_path)
    tools, _ = _tools(database)
    run = _run(chat)
    shapes: tuple[JsonObject, ...] = (
        {"text": "no recipient"},
        {"to": "+15551234567", "text": ""},
        {"to": "Mom", "text": "hi"},
        {"to": "+15551234567", "text": "x" * (MAX_SEND_CHARS + 1)},
        {"to": "+15551234567", "text": "hi", "send": True},
    )
    for arguments in shapes:
        assert _call(tools, "message_draft", arguments, run).is_error
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM message_drafts").fetchone() == (0,)
    assert store.get("missing") is None


def test_a_block_on_mac_control_refuses_a_draft_before_storage(tmp_path: Path) -> None:
    database, store, chat = _store(tmp_path)
    gate = _RefusingGate()
    tools, _ = _tools(database, gate=gate)
    result = _call(tools, "message_draft", {"to": "+15551234567", "text": "hi"}, _run(chat))
    assert result == ToolResult("Blocked by permissions: desktop_control.", True)
    assert gate.checked == ["message_draft"]
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM message_drafts").fetchone() == (0,)
    assert store.get("missing") is None


def test_the_draft_item_decodes_and_has_a_fixed_fallback() -> None:
    item = message_draft_item("draft-1", "+15551234567", "x" * 500)
    assert len(item.preview) <= 280 and item.fallback == MESSAGE_DRAFT_TEXT
    decoded = decode_items(f"[{item.model_dump_json()}]", 1)
    assert decoded == [item]


def test_the_recipient_is_sent_as_a_list_like_a_mail_draft() -> None:
    """Task 883 (dot's audit of #1016): a string ``to`` failed every shipped
    app's history decode, which reads ``to`` as ``[String]`` on any item."""
    item = message_draft_item("draft-1", "+15551234567", "hi")
    assert item.model_dump(mode="json")["to"] == ["+15551234567"]


def test_a_draft_stored_with_a_string_recipient_still_reads() -> None:
    """Task 883: main stored ``to`` as a string for a few hours; those rows
    read as a one-recipient list, and the other items of the reply stay."""
    stored = (
        '[{"id": "draft-1", "type": "message_draft", "fallback": "f", "to": "+15551234567",'
        ' "preview": "hi"}, {"id": "draft-2", "type": "message_draft", "fallback": "f",'
        ' "to": "", "preview": "hi"}]'
    )
    decoded = decode_items(stored, 1)
    assert decoded is not None
    assert [item.to for item in decoded if isinstance(item, MessageDraftItem)] == [
        ["+15551234567"],
        [],
    ]
