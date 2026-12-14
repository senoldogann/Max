"""Replies to Max's drafts come back to the drafting chat (task 612)."""

import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.mail.adapter import AppleMail
from maxd.mail.logic import IncomingReply
from maxd.mail.replies import MailReplyWatch, route_replies
from maxd.mail.runner import ScriptFailed
from maxd.rich_items import MailReplyItem, decode_items
from maxd.store import ConversationStore, initialize_database
from maxd.store.conversation_delete import delete_conversation
from maxd.store.mail_drafts import MailDraftStore, PendingDraft

_NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


class _Runner:
    def __init__(self, *answers: str | int) -> None:
        self.answers = list(answers)
        self.scripts: list[str] = []

    def run(self, script: str, timeout: float) -> str:
        self.scripts.append(script)
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            raise ScriptFailed(answer)
        return answer


def _draft(message_id: str, chat: str = "c1") -> PendingDraft:
    return PendingDraft("d-" + message_id, chat, message_id, _NOW)


def _reply(message_id: str, *refers: str) -> IncomingReply:
    return IncomingReply(message_id, refers, "s@x.example", "Re: Lunch", None)


def test_routing_follows_message_ids_only() -> None:
    drafts = [_draft("d1@mac", "c1"), _draft("d2@mac", "c2")]
    routed = route_replies(
        [
            _reply("r1@y", "d2@mac"),
            _reply("r2@y", "other@z"),
            _reply("d1@mac", "d1@mac"),  # the draft itself, sent to the owner
            _reply("r3@y", "zz@q", "d1@mac"),
        ],
        drafts,
    )
    assert [(item.reply.message_id, item.draft.conversation_id) for item in routed] == [
        ("r1@y", "c2"),
        ("r3@y", "c1"),
    ]


def _chat_with_draft(tmp_path: Path) -> tuple[Path, str]:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    chat = ConversationStore(database).create_conversation("drafting chat").id
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            ("r", chat, "done", "2026-12-14T00:00:00+00:00"),
        )
    MailDraftStore(database).record(chat, "r", "d1@mac")
    return database, chat


_FOUND = json.dumps(
    {
        "running": True,
        "messages": [
            {
                "message_id": "<r1@y>",
                "in_reply_to": "<d1@mac>",
                "references": "",
                "sender": "Ayşe <ayse@x.example>",
                "subject": "Re: Lunch",
                "received": None,
            }
        ],
    }
)


def test_a_reply_is_posted_once_into_the_drafting_chat(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    database, chat = _chat_with_draft(tmp_path)
    runner = _Runner(_FOUND, _FOUND)
    watch = MailReplyWatch(MailDraftStore(database), AppleMail(runner), datetime.now)
    with caplog.at_level(logging.INFO):
        asyncio.run(watch.sweep_once())
        asyncio.run(watch.sweep_once())
    messages = ConversationStore(database).list_messages(chat)
    assert len(messages) == 1
    [message] = messages
    assert message.role == "assistant"
    assert message.text == "A reply to your draft arrived in Mail."
    [item] = decode_items(message.items_json, message.items_schema) or []
    assert isinstance(item, MailReplyItem) and item.message_id == "r1@y"
    assert (item.sender, item.subject) == ("Ayşe <ayse@x.example>", "Re: Lunch")
    assert '"drafts":["d1@mac"]' in runner.scripts[0]
    logged = " ".join(record.getMessage() + str(record.__dict__) for record in caplog.records)
    assert "Ayşe" not in logged and "Lunch" not in logged


def test_nothing_runs_without_drafts_and_a_closed_mail_posts_nothing(tmp_path: Path) -> None:
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    idle = _Runner()
    assert MailReplyWatch(MailDraftStore(database), AppleMail(idle), datetime.now).sweep() == 0
    assert idle.scripts == []
    database, chat = _chat_with_draft(tmp_path / "second")
    closed = _Runner('{"running": false}')
    assert MailReplyWatch(MailDraftStore(database), AppleMail(closed), datetime.now).sweep() == 0
    assert ConversationStore(database).list_messages(chat) == []


def test_old_drafts_stop_being_watched(tmp_path: Path) -> None:
    database, _ = _chat_with_draft(tmp_path)
    runner = _Runner()
    later = datetime.now(UTC) + timedelta(days=31)
    assert MailReplyWatch(MailDraftStore(database), AppleMail(runner), lambda: later).sweep() == 0
    assert runner.scripts == []


def test_a_failed_sweep_logs_its_kind_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    database, _ = _chat_with_draft(tmp_path)
    watch = MailReplyWatch(MailDraftStore(database), AppleMail(_Runner(-1743)), datetime.now)
    with caplog.at_level(logging.WARNING):
        asyncio.run(watch.sweep_once())
    assert [record.getMessage() for record in caplog.records] == ["mail_reply_sweep_failed"]


def test_deleting_the_chat_deletes_its_drafts(tmp_path: Path) -> None:
    database, chat = _chat_with_draft(tmp_path)
    runner = _Runner(_FOUND)
    MailReplyWatch(MailDraftStore(database), AppleMail(runner), datetime.now).sweep()
    assert delete_conversation(database, tmp_path / "attachments", chat) == "deleted"
    assert MailDraftStore(database).pending(datetime(2000, 1, 1, tzinfo=UTC)) == ()
