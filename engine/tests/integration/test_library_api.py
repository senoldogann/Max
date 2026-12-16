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
    assert "library" in answer.json()["features"]
