"""The library listing's read over a real store: SQL order, ties, kinds and the limit (task 731).

Found by dot's audit of main d7a237a5 (task 731): ``list_library`` read
every attachment row and sorted them in Python for a page of twenty.
These tests pin that the filtering, sorting and limit run in SQL and
that the result still equals the old Python ordering.
"""

import sqlite3
import struct
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from maxd.attachments.records import AttachmentKind
from maxd.library import LibraryItem, LibraryKind
from maxd.store import library as library_store
from maxd.store.db import connect, migrate

#: One stored row: id, kind, media type, created time.
type _Seed = tuple[str, AttachmentKind, str, str]

_MEDIA_TYPES: dict[AttachmentKind, str] = {
    "image": "image/png",
    "pdf": "application/pdf",
    "text": "text/plain",
    "video": "video/mp4",
}

_ITEM_KINDS: dict[AttachmentKind, LibraryKind] = {
    "image": "media",
    "pdf": "file",
    "text": "file",
    "video": "media",
}


def _store(tmp_path: Path, seeds: list[_Seed]) -> Path:
    path = tmp_path / "max.db"
    with closing(connect(path)) as db:
        migrate(db)
        db.execute("INSERT INTO conversations (id, created_at) VALUES ('chat', '2026-12-01')")
        for key, kind, media_type, created_at in seeds:
            db.execute(
                "INSERT INTO attachments (id, conversation_id, message_id, kind, name,"
                " media_type, byte_size, sha256, width, height, page_count, created_at,"
                " run_id) VALUES (?, 'chat', NULL, ?, ?, ?, 1, 'sha', ?, ?, ?, ?, NULL)",
                (
                    key,
                    kind,
                    f"{key}.bin",
                    media_type,
                    1 if kind == "image" else None,
                    1 if kind == "image" else None,
                    1 if kind == "pdf" else None,
                    created_at,
                ),
            )
        db.commit()
    return path


def _python_order(seeds: list[_Seed], limit: int) -> list[str]:
    """The ordering the old Python sort gave: created time, then id, newest first."""
    ordered = sorted(seeds, key=lambda seed: (seed[3], seed[0]), reverse=True)
    return [seed[0] for seed in ordered[:limit]]


def _ids(listing: list[LibraryItem]) -> list[str]:
    return [entry.id for entry in listing]


@pytest.mark.parametrize("kind", ["image", "pdf", "text", "video"])
def test_every_stored_kind_lists_with_its_item_kind(tmp_path: Path, kind: AttachmentKind) -> None:
    """Found by dot's audit of main d7a237a5 (task 731): a video listed as ``file``."""
    path = _store(tmp_path, [("a", kind, _MEDIA_TYPES[kind], "2026-12-01T10:00:00+00:00")])
    listing = library_store.list_library(path, tmp_path, 5)
    assert [(entry.id, entry.kind, entry.content_type) for entry in listing] == [
        ("a", _ITEM_KINDS[kind], _MEDIA_TYPES[kind])
    ]


def test_the_listing_carries_the_carrying_message_id(tmp_path: Path) -> None:
    """Task 914: "Go to chat" scrolls to the message that carried the item."""
    path = _store(tmp_path, [("a", "image", "image/png", "2026-12-01T10:00:00+00:00")])
    with closing(connect(path)) as db:
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('msg-1', 'chat', 'user', 'hi', '2026-12-01T10:00:00+00:00')"
        )
        db.execute("UPDATE attachments SET message_id = 'msg-1' WHERE id = 'a'")
        db.commit()
    listing = library_store.list_library(path, tmp_path, 5)
    assert [(entry.id, entry.conversation_id, entry.message_id) for entry in listing] == [
        ("a", "chat", "msg-1")
    ]


def test_the_listing_carries_chat_title_and_video_metadata(tmp_path: Path) -> None:
    """Task 871 slice 3: title by join, video size/duration from its headers."""
    path = _store(tmp_path, [("a", "video", "video/mp4", "2026-12-01T10:00:00+00:00")])
    with closing(connect(path)) as db:
        db.execute("UPDATE conversations SET title = 'Trip' WHERE id = 'chat'")
        db.commit()

    def box(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I4s", len(payload) + 8, kind) + payload

    mvhd = box(b"mvhd", struct.pack(">4sIIII", b"\0" * 4, 0, 0, 600, 7500) + b"\0" * 80)
    tkhd = box(b"tkhd", b"\0" * 84 + struct.pack(">II", 1920 << 16, 1080 << 16))
    (tmp_path / "a").write_bytes(box(b"moov", mvhd + box(b"trak", tkhd)))
    [entry] = library_store.list_library(path, tmp_path, 5)
    assert (entry.chat_title, entry.width, entry.height) == ("Trip", 1920, 1080)
    assert entry.duration_seconds == 12.5


def test_tied_created_times_break_by_id_descending(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 731)."""
    tied = "2026-12-01T10:00:00+00:00"
    seeds: list[_Seed] = [
        ("b", "pdf", "application/pdf", tied),
        ("d", "image", "image/png", tied),
        ("a", "video", "video/mp4", tied),
        ("c", "text", "text/plain", tied),
    ]
    path = _store(tmp_path, seeds)
    assert _ids(library_store.list_library(path, tmp_path, 3)) == ["d", "c", "b"]


def test_the_sql_page_equals_the_old_python_ordering(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 731)."""
    kinds: list[AttachmentKind] = ["image", "pdf", "text", "video"]
    seeds: list[_Seed] = [
        (
            f"id-{index:03d}",
            kinds[index % 4],
            _MEDIA_TYPES[kinds[index % 4]],
            f"2026-12-{1 + index % 7:02d}T10:00:00+00:00",
        )
        for index in range(60)
    ]
    path = _store(tmp_path, seeds)
    for limit in (1, 7, 20, 60, 200):
        assert _ids(library_store.list_library(path, tmp_path, limit)) == _python_order(
            seeds, limit
        )


def test_the_limit_runs_in_sql_and_only_a_page_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found by dot's audit of main d7a237a5 (task 731): every row was read for a page."""
    seeds: list[_Seed] = [
        (f"id-{index:02d}", "text", "text/plain", "2026-12-01T10:00:00+00:00")
        for index in range(30)
    ]
    path = _store(tmp_path, seeds)
    statements: list[str] = []
    real_connect: Callable[[Path], sqlite3.Connection] = connect

    def traced(database_path: Path) -> sqlite3.Connection:
        connection = real_connect(database_path)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(library_store, "connect", traced)
    assert len(library_store.list_library(path, tmp_path, 2)) == 2
    reads = [sql for sql in statements if "FROM attachments" in sql]
    assert len(reads) == 1
    assert "ORDER BY a.created_at DESC, a.id DESC LIMIT" in reads[0]
