"""Deleting a chat ends what still points at it: stream readers and late sends."""

import asyncio
import threading
from datetime import UTC, datetime
from pathlib import Path

from maxd.providers.base import Done
from maxd.store import ConversationStore, RunStore, db
from maxd.store.chat_queue import accept_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.mail_drafts import MailDraftStore, ReplyNotice
from maxd.store.run_wake import RunChangeWaiter
from support.run_store import finish_run


def test_deleting_a_chat_wakes_its_runs_readers(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    runs = RunStore(path)
    run = runs.create_run(chat.id)
    finish_run(runs, run.id, Done())

    async def scenario() -> None:
        with RunChangeWaiter(path, run.id) as waiter:
            outcome: list[str] = []
            writer = threading.Thread(
                target=lambda: outcome.append(
                    delete_conversation(path, path.parent / "attachments", chat.id)
                )
            )
            writer.start()
            # The fallback poll is far away; only the wake returns this fast.
            await asyncio.wait_for(waiter.wait(30), timeout=5)
            writer.join()
        assert outcome == ["deleted"]
        status, _started, events = runs.stream_batch(run.id, 0)
        assert status is None
        assert events == []

    asyncio.run(scenario())


def test_a_send_into_a_deleted_chat_queues_no_run(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)

    assert delete_conversation(path, path.parent / "attachments", chat.id) == "deleted"
    assert accept_chat_message(path, chat.id, "hello", "claude-subscription", None, ()) is None
    with db.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM runs").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM messages").fetchone() == (0,)


def test_deleting_a_chat_deletes_its_mail_drafts_and_routed_replies(tmp_path: Path) -> None:
    """review-522-r1, nit 12: the delete order for mail rows had no case here;
    ``mail_draft_replies`` names ``mail_drafts``, which names the chat's runs."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    other = ConversationStore(path).create_conversation(None)
    runs = RunStore(path)
    drafts = MailDraftStore(path)
    for conversation, message_id in ((chat.id, "d1@mac"), (other.id, "d2@mac")):
        run = runs.create_run(conversation)
        finish_run(runs, run.id, Done())
        drafts.record(conversation, run.id, message_id)
    for draft in drafts.pending(datetime(2000, 1, 1, tzinfo=UTC)):
        notice = ReplyNotice("A reply to your draft arrived in Mail.", None, None)
        assert drafts.deliver(draft, f"reply-{draft.message_id}", notice)

    assert delete_conversation(path, path.parent / "attachments", chat.id) == "deleted"
    with db.connect(path) as connection:
        assert connection.execute("SELECT message_id FROM mail_drafts").fetchall() == [("d2@mac",)]
        assert connection.execute("SELECT reply_message_id FROM mail_draft_replies").fetchall() == [
            ("reply-d2@mac",)
        ]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
