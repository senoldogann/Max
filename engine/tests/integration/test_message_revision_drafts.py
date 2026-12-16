"""Message drafts go with the turn an edit or ask-again cuts (task 883).

Found in dot's audit of #1016 (task 866): ``revise_message`` deleted the
cut reply and its ``message_draft`` card but left the draft row pending,
so a later send or edit action could act on a draft the owner no longer
saw. The cut now deletes the pending drafts of the cut runs and of the
re-asked turn's old run in the same transaction; earlier turns keep theirs.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

from maxd.providers.base import Done
from maxd.rich_items import encode_items, message_draft_item
from maxd.store import ConversationStore, Run, RunStore, db
from maxd.store.chat_queue import claim_next_chat_message, finish_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.message_drafts import MessageDraftStore
from maxd.store.message_revise import revise_message
from maxd.store.run_resume import claim_manual_resume


class _Chat:
    def __init__(self, tmp_path: Path) -> None:
        self.path = tmp_path / "maxd.sqlite3"
        self.attachments = tmp_path / "attachments"
        db.initialize_database(self.path)
        self.chats = ConversationStore(self.path)
        self.id = self.chats.create_conversation(None).id
        self.drafts = MessageDraftStore(self.path)
        self.clock = 0

    def turn(self, run_id: str, replied: bool) -> tuple[str, str | None, str]:
        """An owner message, its reply when ``replied``, and the run's draft."""
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
                (run_id, self.id, "done" if replied else "error", self._stamp()),
            )
        owner = self._message("user", "ask", run_id, None)
        draft = self.drafts.create(self.id, run_id, "+15551234567", "On my way")
        if not replied:
            return owner, None, draft.id
        items = encode_items([message_draft_item(draft.id, draft.recipient, draft.text)])
        return owner, self._message("assistant", "drafted", run_id, items), draft.id

    def start_resume(self, parent: str) -> Run:
        child = claim_manual_resume(self.path, parent, "Continue", "fake")
        assert child is not None
        run = claim_next_chat_message(self.path, self.id)
        assert run is not None and run.id == child
        return run

    def failed_resume(self, parent: str) -> tuple[str, str]:
        run = self.start_resume(parent)
        draft = self.drafts.create(self.id, run.id, "+15551234567", "Still on my way")
        assert RunStore(self.path).try_interrupt_run(run.id, "interrupted")
        return run.id, draft.id

    def revise(self, message_id: str, text: str | None) -> None:
        assert revise_message(self.path, self.attachments, self.id, message_id, text, "fake", None)

    def pending(self) -> set[str]:
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id FROM message_drafts WHERE status = 'pending'"
            ).fetchall()
        return {row[0] for row in rows}

    def _message(self, role: str, text: str, run_id: str, items: str | None) -> str:
        message = self.chats.add_message(
            self.id, role, text, items_json=items, items_schema=1 if items else None
        )
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "UPDATE messages SET run_id = ?, created_at = ? WHERE id = ?",
                (run_id, self._stamp(), message.id),
            )
        return message.id

    def _stamp(self) -> str:
        self.clock += 1
        return f"2026-12-16T10:00:{self.clock:02d}+00:00"


def test_editing_a_turn_deletes_its_draft_and_keeps_earlier_ones(tmp_path: Path) -> None:
    chat = _Chat(tmp_path)
    _owner, _reply, kept = chat.turn("run-a", replied=True)
    owner, _reply, cut = chat.turn("run-b", replied=True)

    chat.revise(owner, "edited")

    assert chat.pending() == {kept}
    assert chat.drafts.get(cut) is None


def test_asking_a_reply_again_deletes_its_draft(tmp_path: Path) -> None:
    chat = _Chat(tmp_path)
    _owner, _reply, kept = chat.turn("run-a", replied=True)
    _owner, reply, _cut = chat.turn("run-b", replied=True)
    assert reply is not None

    chat.revise(reply, None)

    assert chat.pending() == {kept}


def test_asking_an_owner_turn_again_deletes_its_draft(tmp_path: Path) -> None:
    chat = _Chat(tmp_path)
    _owner, _reply, kept = chat.turn("run-a", replied=True)
    owner, _reply, _cut = chat.turn("run-b", replied=True)

    chat.revise(owner, None)

    assert chat.pending() == {kept}


def test_editing_an_early_turn_deletes_every_later_draft(tmp_path: Path) -> None:
    chat = _Chat(tmp_path)
    owner, _reply, _first = chat.turn("run-a", replied=True)
    chat.turn("run-b", replied=True)

    chat.revise(owner, "edited")

    assert chat.pending() == set()


def test_a_draft_of_a_run_that_stored_no_reply_goes_with_its_turn(tmp_path: Path) -> None:
    """The failed run's draft has no card in any message: its run is the
    re-asked owner turn's old run."""
    chat = _Chat(tmp_path)
    _owner, _reply, kept = chat.turn("run-a", replied=True)
    owner, reply, _cut = chat.turn("run-b", replied=False)
    assert reply is None

    chat.revise(owner, "edited")

    assert chat.pending() == {kept}


def test_a_closed_draft_stays_with_its_record(tmp_path: Path) -> None:
    chat = _Chat(tmp_path)
    owner, _reply, closed = chat.turn("run-a", replied=True)
    with closing(sqlite3.connect(chat.path)) as connection, connection:
        connection.execute("UPDATE message_drafts SET status = 'discarded' WHERE id = ?", (closed,))

    chat.revise(owner, "edited")

    draft = chat.drafts.get(closed)
    assert draft is not None and draft.status == "discarded"


def test_deleting_the_chat_deletes_its_drafts(tmp_path: Path) -> None:
    chat = _Chat(tmp_path)
    chat.turn("run-a", replied=True)

    assert delete_conversation(chat.path, chat.attachments, chat.id, media_root=None) == "deleted"

    with closing(sqlite3.connect(chat.path)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM message_drafts").fetchone() == (0,)


def test_edit_drops_only_pending_drafts_of_the_revised_resume_chain(tmp_path: Path) -> None:
    """Task 896, review of #1047: interrupted attempts have no message of their own."""
    chat = _Chat(tmp_path)
    _, _, earlier = chat.turn("run-a", replied=False)
    _, kept = chat.failed_resume("run-a")
    owner, _, initial = chat.turn("run-b", replied=False)
    first, middle = chat.failed_resume("run-b")
    last, pending = chat.failed_resume(first)
    closed = chat.drafts.create(chat.id, last, "+15551234567", "Not pending")
    with closing(sqlite3.connect(chat.path)) as connection, connection:
        connection.execute("UPDATE message_drafts SET status = 'sent' WHERE id = ?", (closed.id,))

    chat.revise(owner, "edited")

    assert chat.pending() == {earlier, kept}
    for draft_id in (initial, middle, pending):
        assert chat.drafts.get(draft_id) is None
    saved = chat.drafts.get(closed.id)
    assert saved is not None and saved.status == "sent"


def test_ask_again_drops_a_failed_attempts_draft_before_the_final_reply(tmp_path: Path) -> None:
    """Task 896, review of #1047: a reply can skip an intermediate attempt's draft."""
    chat = _Chat(tmp_path)
    chat.turn("run-a", replied=False)
    first, middle = chat.failed_resume("run-a")
    final = chat.start_resume(first)
    assert finish_chat_message(chat.path, final, Done(), "finished")
    owner, reply = chat.chats.list_messages(chat.id)
    assert reply.role == "assistant"

    chat.revise(reply.id, None)

    assert chat.drafts.get(middle) is None
    assert [m.id for m in chat.chats.list_messages(chat.id)] == [owner.id]


def test_an_earlier_edit_also_drops_a_later_attempts_draft(tmp_path: Path) -> None:
    """Task 896, review of #1047: the cut includes later turns and their attempts."""
    chat = _Chat(tmp_path)
    owner, _, _ = chat.turn("run-a", replied=True)
    chat.turn("run-b", replied=False)
    _, pending = chat.failed_resume("run-b")

    chat.revise(owner, "edited")

    assert chat.drafts.get(pending) is None
