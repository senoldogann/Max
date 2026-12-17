"""The library listing over the real store: uploads and drawn pictures (task 572).

The route reads only stored rows, so the test saves an upload through
the real attachment route and a drawn picture through the drawn-image
store, then checks the listing's order, fields and paging.
"""

from datetime import UTC, datetime
from pathlib import Path

from maxd.settings import Settings
from maxd.store.db import connect
from maxd.store.drawn_images import DrawnImageStore, DrawnPicture
from support.attachments import png, text_file
from support.attachments_api import RecordingProvider, client_for, conversation, upload


def test_the_library_lists_uploads_and_drawn_pictures_newest_first(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    chat = conversation(client)
    photo = upload(client, chat, png(2, 2, False), "photo.png")
    notes = upload(client, chat, text_file("kek"), "notes.txt")
    drawing = DrawnPicture(b"\x89PNG\r\n\x1a\n", 2, 2)
    drawn = DrawnImageStore(settings.database_path, settings.attachments_dir).save(
        "run-id", chat, drawing, datetime(2026, 12, 15, 12, tzinfo=UTC)
    )
    # Distinct created times, oldest to newest, pin the expected order.
    with connect(settings.database_path) as db:
        for created_at, key in (
            ("2026-12-15T10:00:00+00:00", photo),
            ("2026-12-15T11:00:00+00:00", notes),
        ):
            db.execute("UPDATE attachments SET created_at = ? WHERE id = ?", (created_at, key))

    listing = client.get("/v1/library?limit=3")
    assert listing.status_code == 200
    items = listing.json()
    assert [item["id"] for item in items] == [drawn, notes, photo]
    assert items[0] == {
        "id": drawn,
        "kind": "media",
        "source": "max",
        "name": "drawing.png",
        "content_type": "image/png",
        "size": len(drawing.data),
        "created_at": "2026-12-15T12:00:00+00:00",
        "conversation_id": chat,
        "message_id": None,
        "chat_title": None,
        "width": 2,
        "height": 2,
        "duration_seconds": None,
    }
    assert items[1]["kind"] == "file"
    assert items[1]["source"] == "you"
    assert items[1]["name"] == "notes.txt"
    assert items[1]["content_type"] == "text/plain"
    assert items[1]["size"] == len(text_file("kek"))
    assert items[1]["conversation_id"] == chat
    assert items[2]["kind"] == "media"
    assert items[2]["source"] == "you"
    assert items[2]["name"] == "photo.png"

    paged = client.get("/v1/library?limit=2")
    assert paged.status_code == 200
    assert [item["id"] for item in paged.json()] == [drawn, notes]


def test_the_version_answer_lists_the_library_feature(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    answer = client.get("/v1/version")
    assert answer.status_code == 200
    assert {"library", "library_metadata"} <= set(answer.json()["features"])


def test_a_reply_picture_reaches_its_chat_but_not_the_next_prompt_as_pixels(
    tmp_path: Path,
) -> None:
    """Task 917: verify the existing delivery path with a synthetic drawing, not a screen."""
    from maxd.providers.base import Done
    from maxd.store.chat_queue import (
        accept_chat_message,
        claim_next_chat_message,
        finish_chat_message,
    )
    from support.attachments_api import wait_finished

    settings = Settings(data_dir=tmp_path)
    provider = RecordingProvider()
    with client_for(settings, provider) as client:
        chat = conversation(client)
        other = conversation(client)
        db = settings.database_path
        key = accept_chat_message(db, chat, "A picture", "scripted", None)
        run = claim_next_chat_message(db, chat)
        assert run is not None and run.id == key
        picture = DrawnPicture(png(16, 16, metadata=False), 16, 16)
        media_id = DrawnImageStore(db, settings.attachments_dir).save(
            run.id, chat, picture, datetime(2026, 12, 15, 12, tzinfo=UTC)
        )
        assert finish_chat_message(db, run, Done(), "Here it is.")
        path = f"/v1/conversations/{chat}/messages"
        reply = client.get(path).json()[-1]
        assert reply["role"] == "assistant"
        assert [item["id"] for item in reply["attachments"]] == [media_id]
        assert client.get(f"/v1/conversations/{other}/messages").json() == []
        listing = client.get("/v1/library?limit=2")
        assert listing.status_code == 200
        [item] = listing.json()
        assert (item["id"], item["conversation_id"], item["kind"]) == (media_id, chat, "media")
        assert client.get(f"/v1/attachments/{media_id}").content == picture.data
        posted = client.post(path, json={"text": "Thanks"})
        assert posted.status_code == 201
        wait_finished(settings, str(posted.json()["run_id"]))
        [stub] = [file for turn in provider.calls[-1] for file in turn.attachments]
        assert (stub.id, stub.data) == (media_id, None)
