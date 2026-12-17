"""Integration test: the library thumbnail route (task 871, slice 1).

The grid must not download originals: the engine downscales a stored image
once, caches it on disk under ``attachments/thumbnails/`` keyed by id, size
and source digest, and the cache goes with the attachment on delete and
with the whole ``attachments/`` tree on erase.
"""

import io
import os
import time
from pathlib import Path
from uuid import uuid4

import httpx
from PIL import Image

from maxd.privacy.erase import erase_max
from maxd.settings import Settings
from maxd.store.attachments import AttachmentStore
from support.attachments import png as png_header
from support.attachments_api import (
    RecordingProvider,
    client_for,
    conversation,
    upload,
    wait_finished,
)


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 30)).save(buffer, "PNG")
    return buffer.getvalue()


def _thumbnail(client: httpx.Client, key: str, size: str = "small") -> httpx.Response:
    return client.get(f"/v1/attachments/{key}/thumbnail", params={"size": size})


def _cache_files(settings: Settings) -> list[Path]:
    cache = settings.attachments_dir / "thumbnails"
    return sorted(cache.iterdir()) if cache.is_dir() else []


def test_thumbnail_downscales_once_and_then_serves_the_cache(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        key = upload(client, chat, _png(1200, 600), "photo.png")

        first = _thumbnail(client, key)
        assert first.status_code == 200, first.text
        assert first.headers["content-type"] == "image/jpeg"
        with Image.open(io.BytesIO(first.content)) as thumb:
            assert thumb.size == (256, 128)

        cached = _cache_files(settings)
        assert len(cached) == 1
        assert key in cached[0].name and "small" in cached[0].name
        inode = cached[0].stat().st_ino
        os.utime(cached[0], (1_000_000, 1_000_000))

        second = _thumbnail(client, key)
        assert second.status_code == 200
        assert second.content == first.content
        # Same file, not re-encoded; the hit refreshed its place in the prune.
        assert _cache_files(settings)[0].stat().st_ino == inode
        assert _cache_files(settings)[0].stat().st_mtime > 1_000_000

        medium = _thumbnail(client, key, "medium")
        assert medium.status_code == 200
        with Image.open(io.BytesIO(medium.content)) as thumb:
            assert thumb.size == (768, 384)
        assert len(_cache_files(settings)) == 2

        refused = _thumbnail(client, key, "huge")
        assert refused.status_code == 422


def test_a_deleted_attachment_answers_404_and_its_cache_is_gone(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        key = upload(client, chat, _png(800, 800), "photo.png")
        assert _thumbnail(client, key).status_code == 200
        assert _cache_files(settings)

        deleted = client.delete(f"/v1/attachments/{key}")
        assert deleted.status_code == 204, deleted.text
        assert _cache_files(settings) == []
        assert _thumbnail(client, key).status_code == 404
        assert _thumbnail(client, str(uuid4())).status_code == 404


def test_a_missing_original_answers_404_even_with_a_warm_cache(tmp_path: Path) -> None:
    """dot's review of #1147 (msg 8623): a cache hit was served before the
    original was checked, so a thumbnail outlived a stored file that the
    download route already answers 404 for."""
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        key = upload(client, chat, _png(800, 800), "photo.png")
        assert _thumbnail(client, key).status_code == 200
        assert _cache_files(settings)

        (settings.attachments_dir / key).unlink()

        assert client.get(f"/v1/attachments/{key}").status_code == 404
        assert _thumbnail(client, key).status_code == 404


def test_erase_removes_the_thumbnail_cache(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        key = upload(client, chat, _png(800, 800), "photo.png")
        assert _thumbnail(client, key).status_code == 200
        assert _cache_files(settings)

    erase_max(settings)
    assert not (settings.attachments_dir / "thumbnails").exists()


def test_a_non_image_and_a_bomb_are_refused_without_a_cache_entry(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        note = upload(client, chat, b"plain words", "note.txt")
        refused = _thumbnail(client, note)
        assert refused.status_code == 415, refused.text

        key = upload(client, chat, _png(64, 64), "photo.png")
        # The stored file is swapped for a header claiming 20000x20000:
        # the route must refuse from the header, before decoding pixels.
        (settings.attachments_dir / key).write_bytes(png_header(20000, 20000, metadata=False))
        bomb = _thumbnail(client, key)
        assert bomb.status_code == 413, bomb.text
        assert _cache_files(settings) == []


def test_a_deleted_conversation_leaves_no_thumbnail_behind(tmp_path: Path) -> None:
    """Security review of #1131: conversation delete unlinked the original
    but left its cached thumbnail on disk."""
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        key = upload(client, chat, _png(800, 800), "photo.png")
        posted = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "look", "attachment_ids": [key]},
        )
        assert posted.status_code == 201, posted.text
        wait_finished(settings, str(posted.json()["run_id"]))
        assert _thumbnail(client, key).status_code == 200
        assert _cache_files(settings)

        deleted = client.delete(f"/v1/conversations/{chat}")
        assert deleted.status_code == 204, deleted.text
        assert not (settings.attachments_dir / key).exists()
        assert _cache_files(settings) == []


def test_an_edit_that_drops_an_attached_message_leaves_no_thumbnail(tmp_path: Path) -> None:
    """Security review of #1131: edit and ask-again unlinked the cut
    message's original but left its cached thumbnail on disk."""
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        first = client.post(f"/v1/conversations/{chat}/messages", json={"text": "first"})
        assert first.status_code == 201, first.text
        wait_finished(settings, str(first.json()["run_id"]))
        key = upload(client, chat, _png(800, 800), "photo.png")
        later = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "later", "attachment_ids": [key]},
        )
        assert later.status_code == 201, later.text
        wait_finished(settings, str(later.json()["run_id"]))
        assert _thumbnail(client, key).status_code == 200
        assert _cache_files(settings)

        path = f"/v1/conversations/{chat}/messages"
        head = client.get(path).json()[0]["id"]
        revised = client.post(f"{path}/{head}/edit", json={"text": "first, edited"})
        assert revised.status_code == 201, revised.text
        wait_finished(settings, str(revised.json()["run_id"]))
        assert not (settings.attachments_dir / key).exists()
        assert _cache_files(settings) == []


def test_the_sweep_removes_a_thumbnail_whose_attachment_has_no_row(tmp_path: Path) -> None:
    """Security review of #1131: a thumbnail published after its row went
    (a request racing the delete) had no owner and no time limit."""
    settings = Settings(data_dir=tmp_path)
    client = client_for(settings, RecordingProvider())
    with client:
        chat = conversation(client)
        key = upload(client, chat, _png(800, 800), "photo.png")
        assert _thumbnail(client, key).status_code == 200
        (kept,) = _cache_files(settings)
        stray = kept.with_name(f"{uuid4()}-small-0123456789abcdef.jpg")
        stray.write_bytes(kept.read_bytes())

        store = AttachmentStore(settings.database_path, settings.attachments_dir)
        store.sweep(time.time())
        assert _cache_files(settings) == [kept]
