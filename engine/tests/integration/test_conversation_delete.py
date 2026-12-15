"""Deleting a chat ends what still points at it: stream readers and late sends."""

import asyncio
import threading
from datetime import UTC, datetime
from pathlib import Path

from maxd.providers.base import Done
from maxd.rich_items import Card, CardImage, cards_item, encode_items
from maxd.store import ConversationStore, RunStore, db
from maxd.store.chat_queue import accept_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.mail_drafts import MailDraftStore, ReplyNotice
from maxd.store.media import MediaStore
from maxd.store.run_wake import RunChangeWaiter
from support.run_store import finish_run

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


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


def _card_message(store: ConversationStore, chat_id: str, media_ids: list[str]) -> None:
    """An assistant message whose cards name ``media_ids`` as their pictures."""
    cards = [
        Card(
            title=f"Shoe {index}",
            url=f"https://shop.example/{index}",
            image=CardImage(kind="media", id=media_id),
        )
        for index, media_id in enumerate(media_ids)
    ]
    store.add_message(
        chat_id,
        "assistant",
        "shoes",
        items_json=encode_items([cards_item("call_1", cards)]),
        items_schema=1,
    )


def test_deleting_a_chat_deletes_pictures_only_its_cards_referenced(tmp_path: Path) -> None:
    """Task 626 review: a stored picture has no conversation link, so
    deleting a chat left its pictures behind. The picture only the
    deleted chat's cards named goes (row and file); one another chat
    still names, and one no card names, stay."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    now = datetime.now(UTC)
    own = media.save("https://shop.example/own.png", _PNG, "image/png", now)
    shared = media.save("https://shop.example/shared.png", _PNG, "image/png", now)
    unreferenced = media.save("https://shop.example/loose.png", _PNG, "image/png", now)
    chats = ConversationStore(path)
    deleted = chats.create_conversation(None)
    kept = chats.create_conversation(None)
    _card_message(chats, deleted.id, [own, shared])
    _card_message(chats, kept.id, [shared])
    own_record = media.get(own)
    assert own_record is not None and media.path(own_record).is_file()

    outcome = delete_conversation(path, tmp_path / "attachments", deleted.id, media_root=media.root)

    assert outcome == "deleted"
    assert media.get(own) is None
    assert not media.path(own_record).exists()
    for survivor in (shared, unreferenced):
        record = media.get(survivor)
        assert record is not None and media.path(record).is_file()


def test_a_malformed_items_row_does_not_block_the_delete(tmp_path: Path) -> None:
    """Task 626 review: the picture scan reads stored items raw, so a
    row another build or a hand edit garbled must not fail the delete
    or protect a picture it cannot name."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    own = media.save("https://shop.example/own.png", _PNG, "image/png", datetime.now(UTC))
    chats = ConversationStore(path)
    deleted = chats.create_conversation(None)
    chats.add_message(deleted.id, "assistant", "garbled", items_json="{nope", items_schema=1)
    _card_message(chats, deleted.id, [own])

    outcome = delete_conversation(path, tmp_path / "attachments", deleted.id, media_root=media.root)

    assert outcome == "deleted"
    assert media.get(own) is None


def test_deleting_a_chat_without_a_media_root_still_deletes_the_row(tmp_path: Path) -> None:
    """Task 626 review: without ``media_root`` the picture row still
    goes in the transaction; only its file is left for the media
    store's orphan sweep."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    own = media.save("https://shop.example/own.png", _PNG, "image/png", datetime.now(UTC))
    chats = ConversationStore(path)
    deleted = chats.create_conversation(None)
    _card_message(chats, deleted.id, [own])
    record = media.get(own)
    assert record is not None

    outcome = delete_conversation(path, tmp_path / "attachments", deleted.id, media_root=None)

    assert outcome == "deleted"
    assert media.get(own) is None
    assert media.path(record).is_file()


def test_a_non_uuid_media_file_name_is_never_unlinked(tmp_path: Path) -> None:
    """Task 626 review: a media row naming a file the store did not
    mint (a hand edit, another build) loses its row on delete, but
    that file is not unlinked."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    own = media.save("https://shop.example/own.png", _PNG, "image/png", datetime.now(UTC))
    media.root.mkdir(parents=True, exist_ok=True)
    foreign = media.root / "not-a-uuid.png"
    foreign.write_bytes(_PNG)
    with db.connect(path) as connection:
        connection.execute("UPDATE media SET file = ? WHERE id = ?", (foreign.name, own))
    chats = ConversationStore(path)
    deleted = chats.create_conversation(None)
    _card_message(chats, deleted.id, [own])

    outcome = delete_conversation(path, tmp_path / "attachments", deleted.id, media_root=media.root)

    assert outcome == "deleted"
    with db.connect(path) as connection:
        row = connection.execute("SELECT count(*) FROM media WHERE id = ?", (own,)).fetchone()
        assert row == (0,)
    assert foreign.is_file()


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
