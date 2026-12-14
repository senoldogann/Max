"""The media cache behind card pictures (docs/rich-replies.md, "Images").

One row per URL hash, one file per row under ``artifacts/media/`` with a
random name, so a card's id says nothing about the URL and the app never
touches a third-party host. A success stays while the 200 MiB cap lets it;
a save past the cap evicts the oldest rows first. A failed fetch writes
nothing, so a broken host is not remembered here.

Writes run beside the run that presented the card: the file is staged in
the directory and only renamed into place inside the row's transaction, as
an attachment is, so a reader never sees a half-written picture.
"""

import os
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.private_data import private_directory
from maxd.store.db import connect_existing, initialize_database

#: How much of the data dir fetched pictures may take before the oldest go.
MAX_STORED_BYTES = 200 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class MediaRecord:
    """One stored picture: its row's fields and the file the row names."""

    id: str
    file: str
    media_type: str
    byte_size: int
    sha256: str
    fetched_at: str


def media_id(url: str) -> str:
    """The card's picture id: the hash of the address it was fetched from."""
    return sha256(url.encode("utf-8")).hexdigest()


class MediaStore:
    """Fetched pictures under ``root``, their rows in ``database_path``."""

    def __init__(self, database_path: Path, root: Path) -> None:
        self.database_path = database_path
        self.root = root

    def has(self, key: str) -> bool:
        """Whether a picture with ``key`` is already stored."""
        initialize_database(self.database_path)
        with closing(connect_existing(self.database_path)) as db:
            return db.execute("SELECT 1 FROM media WHERE id = ?", (key,)).fetchone() is not None

    def get(self, key: str) -> MediaRecord | None:
        """The row for ``key``, or ``None`` when no picture has it."""
        initialize_database(self.database_path)
        with closing(connect_existing(self.database_path)) as db:
            row = db.execute(
                "SELECT id, file, media_type, byte_size, sha256, fetched_at"
                " FROM media WHERE id = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        values = cast("tuple[str, str, str, int, str, str]", row)
        return MediaRecord(*values)

    def path(self, record: MediaRecord) -> Path:
        """Where the bytes of ``record`` live."""
        return self.root / record.file

    def save(self, url: str, data: bytes, media_type: str, now: datetime) -> str:
        """Store ``data`` as the picture for ``url`` and return its id.

        The same address answers the same id, so a second card pointing at a
        fetched picture costs no file and no row.
        """
        key = media_id(url)
        initialize_database(self.database_path)
        private_directory(self.root.parent, "artifacts")
        private_directory(self.root, "media")
        temporary = self._write(data)
        evicted: list[Path] = []
        try:
            with closing(connect_existing(self.database_path)) as db, db:
                if db.execute("SELECT 1 FROM media WHERE id = ?", (key,)).fetchone() is not None:
                    return key
                name = str(uuid4())
                db.execute(
                    "INSERT INTO media (id, file, media_type, byte_size, sha256, fetched_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (key, name, media_type, len(data), sha256(data).hexdigest(), now.isoformat()),
                )
                temporary.replace(self.root / name)
                evicted = _evict(db, self.root)
        except sqlite3.IntegrityError:
            # Another card stored the same address between the read and the write.
            return key
        finally:
            temporary.unlink(missing_ok=True)
        for path in evicted:
            path.unlink(missing_ok=True)
        return key

    def _write(self, data: bytes) -> Path:
        """``data`` in a private, synced temporary file under the media directory."""
        handle, name = tempfile.mkstemp(prefix=".media-", suffix=".tmp", dir=self.root)
        path = Path(name)
        try:
            with os.fdopen(handle, "wb") as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path


def _evict(db: sqlite3.Connection, root: Path) -> list[Path]:
    """Delete the oldest rows over the cap and return the files to unlink after commit."""
    total = int(
        cast(int, db.execute("SELECT COALESCE(SUM(byte_size), 0) FROM media").fetchone()[0])
    )
    if total <= MAX_STORED_BYTES:
        return []
    removed: list[Path] = []
    rows = db.execute(
        "SELECT id, file, byte_size FROM media ORDER BY fetched_at ASC, id ASC"
    ).fetchall()
    for key, name, size in rows:
        if total <= MAX_STORED_BYTES:
            break
        db.execute("DELETE FROM media WHERE id = ?", (key,))
        total -= int(size)
        removed.append(root / str(name))
    return removed
