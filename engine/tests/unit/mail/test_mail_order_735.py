"""Mail notices in transcript order, draft records off the loop, a monotone
sweep mark: found by dot's audit of main d7a237a5 (task 735)."""

import asyncio
import json
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import override

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.mail import MailTools
from maxd.agent.tools.registry import JsonObject
from maxd.mail.adapter import AppleMail
from maxd.rich_items import ITEMS_SCHEMA, MailDraftItem, encode_items, mail_reply_item
from maxd.store import ConversationStore, initialize_database
from maxd.store.mail_drafts import MailDraftStore, ReplyNotice
from maxd.store.message_revise import revise_message
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_LATER = "2099-01-01T00:00:00+00:00"


def _turn(database: Path, chat: str, run_id: str, created_at: str, ids: tuple[str, str]) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, 'done', ?)",
            (run_id, chat, created_at),
        )
        for message_id, role in zip(ids, ("user", "assistant"), strict=True):
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (message_id, chat, role, message_id, created_at, run_id),
            )


def _chat_with_notice(tmp_path: Path) -> tuple[Path, str]:
    """A drafting turn, its routed reply notice (now), then a later turn."""
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    chat = ConversationStore(database).create_conversation("mail chat").id
    _turn(database, chat, "r1", "2026-12-14T00:00:00+00:00", ("query", "answer"))
    store = MailDraftStore(database)
    store.record(chat, "r1", "d1@mac")
    [draft] = store.pending(datetime(2000, 1, 1, tzinfo=UTC))
    item = mail_reply_item("mail_r1", "s@x.example", "Re: Lunch", "r1@y")
    notice = ReplyNotice("A reply arrived.", encode_items([item]), ITEMS_SCHEMA)
    assert store.deliver(draft, "r1@y", notice)
    _turn(database, chat, "r2", _LATER, ("next", "next-answer"))
    return database, chat


def _shown(database: Path, chat: str) -> list[str]:
    return [
        "notice" if message.run_id is None else message.id
        for message in ConversationStore(database).list_messages(chat)
    ]


def test_a_reply_notice_shows_after_its_source_query(tmp_path: Path) -> None:
    database, chat = _chat_with_notice(tmp_path)
    assert _shown(database, chat) == ["query", "answer", "notice", "next", "next-answer"]


def test_a_reply_notice_survives_an_edit_and_stays_in_order(tmp_path: Path) -> None:
    database, chat = _chat_with_notice(tmp_path)
    new_run = revise_message(database, tmp_path / "att", chat, "query", "edited", "fake", None)
    assert new_run is not None
    assert _shown(database, chat) == ["query", "notice"]


@dataclass(frozen=True, slots=True)
class _HeldStore(MailDraftStore):
    """Records a draft only once the event loop lets it go."""

    loop_thread: int
    entered: threading.Event
    release: threading.Event

    @override
    def record(self, conversation_id: str, run_id: str, message_id: str) -> None:
        self.entered.set()
        if threading.get_ident() == self.loop_thread:
            return  # on the loop nothing could release it: fail without hanging
        assert self.release.wait(HANG_GUARD_SECONDS)
        MailDraftStore.record(self, conversation_id, run_id, message_id)


def test_a_draft_is_recorded_off_the_event_loop(tmp_path: Path) -> None:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    chat = ConversationStore(database).create_conversation("mail chat").id
    _turn(database, chat, "r1", "2026-12-14T00:00:00+00:00", ("query", "answer"))
    answer = {"ok": True, "message_id": "<d1@mac>", "subject": "Lunch", "to": ["a@b.example"]}

    class _Runner:
        def run(self, script: str, timeout: float) -> str:
            return json.dumps(answer)

    async def scenario() -> tuple[bool, bool]:
        store = _HeldStore(database, threading.get_ident(), threading.Event(), threading.Event())
        tools = MailTools(FullAutoGate(), AppleMail(_Runner()), store)
        run = RunContext("r1", "full_auto", None, chat, ConversationTaint(False))
        arguments: JsonObject = {"to": ["a@b.example"], "subject": "Lunch", "body": "Noon?"}
        call = asyncio.create_task(tools.registry().call(run, "mail_draft", arguments))
        assert await asyncio.to_thread(store.entered.wait, HANG_GUARD_SECONDS)
        card_before_record = bool(run.activity.items())
        store.release.set()  # the loop is free while the record waits
        result = await call
        assert not result.is_error, result.text
        [card] = run.activity.items()
        return card_before_record, isinstance(card, MailDraftItem)

    assert asyncio.run(scenario()) == (False, True)
    pending = MailDraftStore(database).pending(datetime(2000, 1, 1, tzinfo=UTC))
    assert [draft.message_id for draft in pending] == ["d1@mac"]


def test_a_late_sweep_worker_never_moves_the_mark_back(tmp_path: Path) -> None:
    store = MailDraftStore(tmp_path / "maxd.sqlite3")
    newer = datetime(2026, 12, 14, 12, 5, tzinfo=UTC)
    store.set_last_sweep(newer)
    store.set_last_sweep(newer - timedelta(seconds=300))
    assert store.last_sweep() == newer
    store.set_last_sweep(newer + timedelta(seconds=1))
    assert store.last_sweep() == newer + timedelta(seconds=1)
