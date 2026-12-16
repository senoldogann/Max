"""Card pictures the cut removes clean up with the edit (task 769).

Found in dot's audit of main d7a237a5 (msg 6905, finding 2): the cut
deleted the messages but left the ``media`` row and file of a picture
their cards named, and once those refs were gone deleting the chat could
not find the orphan either. The revision snapshots the cut cards' media
ids, removes only rows no remaining message names, and unlinks their files
after the commit; a shared picture stays.
"""

from datetime import UTC, datetime
from pathlib import Path

from maxd.providers.base import Done
from maxd.rich_items import Card, CardImage, cards_item, encode_items
from maxd.store import ConversationStore, RunStore, db
from maxd.store.conversation_delete import delete_conversation
from maxd.store.feed import set_feed_picture
from maxd.store.media import MediaStore
from maxd.store.message_revise import revise_message
from support.run_store import finish_run

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _card_message(store: ConversationStore, chat_id: str, media_ids: list[str]) -> str:
    """An assistant message whose cards name ``media_ids`` as their pictures."""
    cards = [
        Card(
            title=f"Shoe {index}",
            url=f"https://shop.example/{index}",
            image=CardImage(kind="media", id=media_id),
        )
        for index, media_id in enumerate(media_ids)
    ]
    message = store.add_message(
        chat_id,
        "assistant",
        "shoes",
        items_json=encode_items([cards_item("call_1", cards)]),
        items_schema=1,
    )
    return message.id


def _set_created_at(path: Path, message_id: str, stamp: str) -> None:
    with db.connect(path) as connection, connection:
        connection.execute("UPDATE messages SET created_at = ? WHERE id = ?", (stamp, message_id))


def _chat_with_card_page(
    tmp_path: Path,
) -> tuple[Path, MediaStore, ConversationStore, str, str, str, str, str]:
    """One chat with an earlier shared card page, an owner message and a
    later card reply naming one own picture and the shared picture."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    media = MediaStore(path, tmp_path / "artifacts" / "media")
    now = datetime.now(UTC)
    own = media.save("https://shop.example/own.png", _PNG, "image/png", now)
    shared = media.save("https://shop.example/shared.png", _PNG, "image/png", now)
    chats = ConversationStore(path)
    chat = chats.create_conversation(None)
    kept = _card_message(chats, chat.id, [shared])
    owner = chats.add_message(chat.id, "user", "first")
    reply = _card_message(chats, chat.id, [own, shared])
    _set_created_at(path, kept, "2026-12-16T10:00:00+00:00")
    _set_created_at(path, owner.id, "2026-12-16T10:00:01+00:00")
    _set_created_at(path, reply, "2026-12-16T10:00:02+00:00")
    return path, media, chats, chat.id, owner.id, reply, own, shared


def test_editing_above_card_pictures_deletes_only_the_orphans(tmp_path: Path) -> None:
    """Task 769: the cut reply's own picture loses its row and file; the
    picture an earlier kept card still names stays."""
    path, media, chats, chat, owner, reply, own, shared = _chat_with_card_page(tmp_path)
    own_record = media.get(own)
    shared_record = media.get(shared)
    assert own_record is not None and media.path(own_record).is_file()
    assert shared_record is not None and media.path(shared_record).is_file()

    run_id = revise_message(
        path, tmp_path / "attachments", chat, owner, "edited", "fake", media.root
    )

    assert run_id is not None
    assert media.get(own) is None
    assert not media.path(own_record).exists()
    record = media.get(shared)
    assert record is not None and media.path(record).is_file()
    kept = chats.list_messages(chat)
    assert [(message.id, message.text) for message in kept if message.role == "user"] == [
        (owner, "edited")
    ]
    assert reply not in [message.id for message in kept]


def test_editing_then_deleting_the_chat_leaves_no_card_picture(tmp_path: Path) -> None:
    """Task 769: before the fix the cut dropped the card refs, so deleting
    the chat afterwards could not find the orphan; the row and file stayed."""
    path, media, _chats, chat, owner, _reply, own, shared = _chat_with_card_page(tmp_path)
    own_record = media.get(own)
    shared_record = media.get(shared)
    assert own_record is not None and shared_record is not None

    run_id = revise_message(
        path, tmp_path / "attachments", chat, owner, "edited", "fake", media.root
    )
    assert run_id is not None
    with db.connect(path) as connection, connection:
        connection.execute("UPDATE runs SET status = 'done' WHERE id = ?", (run_id,))

    assert delete_conversation(path, tmp_path / "attachments", chat, media_root=media.root) == (
        "deleted"
    )
    assert media.get(own) is None
    assert not media.path(own_record).exists()
    # The shared picture's only other card was cut with the chat, so its
    # media row and file go with the conversation delete now.
    assert media.get(shared) is None
    assert not media.path(shared_record).exists()


def test_editing_above_cards_keeps_a_picture_a_feed_run_references(tmp_path: Path) -> None:
    """Task 928: live-reference protection counts Feed pictures too."""
    path, media, chats, chat, owner, _reply, own, _shared = _chat_with_card_page(tmp_path)
    record = media.get(own)
    assert record is not None
    file = media.path(record)
    feed_chat = chats.create_conversation(None)
    runs = RunStore(path)
    run = runs.create_run(feed_chat.id, kind="scheduled")
    finish_run(runs, run.id, Done())
    set_feed_picture(path, run.id, own)

    run_id = revise_message(
        path, tmp_path / "attachments", chat, owner, "edited", "fake", media.root
    )

    assert run_id is not None
    assert media.get(own) is not None
    assert file.is_file()
