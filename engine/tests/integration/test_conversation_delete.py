"""Deleting a chat ends what still points at it: stream readers and late sends."""

import asyncio
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from maxd.providers.base import Done
from maxd.rich_items import Card, CardImage, cards_item, encode_items
from maxd.secret_requests.types import SecretRequestInput
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, db
from maxd.store.chat_queue import accept_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.feed import list_feed, set_feed_picture
from maxd.store.mail_drafts import MailDraftStore, ReplyNotice
from maxd.store.media import MediaStore
from maxd.store.run_wake import RunChangeWaiter
from maxd.store.secret_requests import SecretRequestStore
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


def _chat_with_secret_card(path: Path) -> tuple[str, str, str]:
    """A chat whose running run asked for a secret: (chat, run, card) ids."""
    chat = ConversationStore(path).create_conversation(None)
    run = RunStore(path).create_run(chat.id)
    card = SecretRequestStore(path).open(
        SecretRequestInput(run.id, "GitHub token", "to push", "github.com", "api_key")
    )
    assert card is not None
    return chat.id, run.id, card.id


def _secret_status(path: Path, card_id: str) -> tuple[str] | None:
    with closing(db.connect(path)) as connection:
        return connection.execute(
            "SELECT status FROM secret_requests WHERE id = ?", (card_id,)
        ).fetchone()


def test_deleting_a_stopped_chat_with_an_expired_secret_card_keeps_other_chats(
    tmp_path: Path,
) -> None:
    """Found by dot's audit of main d7a237a5 (task 737).

    Stopping a run expires its pending secret card, and the card row
    kept its foreign key to the run, so the delete failed on it.
    """
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    runs = RunStore(path)
    chat, run, card = _chat_with_secret_card(path)
    other_chat, other_run, other_card = _chat_with_secret_card(path)
    assert runs.try_interrupt_run(run, "Stopped.")
    assert _secret_status(path, card) == ("expired",)

    assert delete_conversation(path, path.parent / "attachments", chat) == "deleted"

    assert _secret_status(path, card) is None
    assert runs.get_run(run) is None
    assert _secret_status(path, other_card) == ("pending",)
    assert runs.get_run(other_run) is not None
    assert ConversationStore(path).get_conversation(other_chat) is not None


def test_deleting_a_chat_with_a_cancelled_secret_card(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 737).

    A card the owner cancelled holds the same foreign key to its run.
    """
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    runs = RunStore(path)
    chat, run, card = _chat_with_secret_card(path)
    tokens = DeviceTokenStore(path)
    device_id = tokens.device_id(tokens.create_device_token("phone"))
    assert device_id is not None
    assert SecretRequestStore(path).cancel(card, device_id) is not None
    finish_run(runs, run, Done())

    assert delete_conversation(path, path.parent / "attachments", chat) == "deleted"

    assert _secret_status(path, card) is None
    assert runs.get_run(run) is None


def _feed_picture_run(path: Path, chat_id: str, media_id: str) -> None:
    """A finished feed run whose item names ``media_id`` as its picture."""
    runs = RunStore(path)
    run = runs.create_run(chat_id, kind="scheduled")
    with closing(db.connect(path)) as connection, connection:
        connection.execute("UPDATE runs SET feed = 1 WHERE id = ?", (run.id,))
    finish_run(runs, run.id, Done())
    set_feed_picture(path, run.id, media_id)


def _shared_picture_chats(tmp_path: Path) -> tuple[Path, MediaStore, str, str, str, Path]:
    """A card chat and a feed-run chat that both name one stored picture."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    shared = media.save("https://shop.example/shared.png", _PNG, "image/png", datetime.now(UTC))
    record = media.get(shared)
    assert record is not None
    chats = ConversationStore(path)
    card_chat = chats.create_conversation(None)
    feed_chat = chats.create_conversation(None)
    _card_message(chats, card_chat.id, [shared])
    _feed_picture_run(path, feed_chat.id, shared)
    return path, media, card_chat.id, feed_chat.id, shared, media.path(record)


def test_deleting_a_chat_frees_a_picture_only_its_feed_run_referenced(tmp_path: Path) -> None:
    """Task 928: a Feed picture is an orphan candidate when its run's chat goes."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    feed_only = media.save("https://news.example/feed.png", _PNG, "image/png", datetime.now(UTC))
    record = media.get(feed_only)
    assert record is not None
    file = media.path(record)
    assert file.is_file()
    chat = ConversationStore(path).create_conversation(None)
    _feed_picture_run(path, chat.id, feed_only)

    assert delete_conversation(path, tmp_path / "attachments", chat.id, media_root=media.root) == (
        "deleted"
    )
    assert media.get(feed_only) is None
    assert not file.exists()


def test_deleting_a_card_chat_keeps_a_picture_its_feed_run_references(tmp_path: Path) -> None:
    """Task 928: another chat's feed run protects the shared picture."""
    path, media, card_chat, feed_chat, shared, file = _shared_picture_chats(tmp_path)

    assert delete_conversation(
        path, tmp_path / "attachments", card_chat, media_root=media.root
    ) == ("deleted")
    assert media.get(shared) is not None
    assert file.is_file()
    assert [(item.conversation_id, item.picture_id) for item in list_feed(path, limit=10)] == [
        (feed_chat, shared)
    ]


def test_deleting_a_feed_chat_keeps_a_card_shared_picture_and_frees_a_feed_only_one(
    tmp_path: Path,
) -> None:
    """Task 928: deleting a feed chat keeps a card's picture and frees its own."""
    path, media, _card_chat, feed_chat, shared, shared_file = _shared_picture_chats(tmp_path)
    feed_only = media.save("https://news.example/only.png", _PNG, "image/png", datetime.now(UTC))
    record = media.get(feed_only)
    assert record is not None
    only_file = media.path(record)
    _feed_picture_run(path, feed_chat, feed_only)

    assert delete_conversation(
        path, tmp_path / "attachments", feed_chat, media_root=media.root
    ) == ("deleted")
    assert media.get(shared) is not None
    assert shared_file.is_file()
    assert media.get(feed_only) is None
    assert not only_file.exists()
