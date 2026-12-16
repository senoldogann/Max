"""The media cache behind card pictures (docs/rich-replies.md, "Images").

One row per picture address, one file per row under ``artifacts/media/``
with a random name. The id a card carries is random too: it says
nothing about the address, and the app never touches a third-party
host. A success stays while the 200 MiB cap lets it; a save past the
cap evicts the oldest rows first. A failed fetch writes nothing, so a
broken host is not remembered here.

Writes run beside the run that presented the card: the file is staged
in the directory and only renamed into place inside the row's
transaction, as an attachment is, so a reader never sees a
half-written picture. A row whose file has gone is repaired by the
next save of its address instead of answering 404 for ever, and
files no row names are swept once they are old enough that no save
can still be staging them.
"""

import os
import sqlite3
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

from maxd.private_data import private_directory
from maxd.store.db import connect_existing, initialize_database

#: How much of the data dir fetched pictures may take before the oldest go.
MAX_STORED_BYTES = 200 * 1024 * 1024
#: The largest picture the store accepts; the fetch caps below this.
MAX_PICTURE_BYTES = 8 * 1024 * 1024
#: The media types a stored picture may carry.
MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"})
#: A file no row names is swept only once it is this old, so a save
#: still staging or renaming its file is never swept under it.
ORPHAN_AGE_SECONDS = 3600.0


@dataclass(frozen=True, slots=True)
class MediaRecord:
    """One stored picture: its row's fields and the file the row names."""

    id: str
    file: str
    media_type: str
    byte_size: int
    sha256: str
    fetched_at: str


def _url_hash(url: str) -> str:
    """The row key for one picture address; never the id a card carries."""
    return sha256(url.encode("utf-8")).hexdigest()


def _is_file_name(name: str) -> bool:
    """Whether ``name`` is one of this store's own random file names."""
    try:
        return str(UUID(name)) == name
    except ValueError:
        return False


class MediaStore:
    """Fetched pictures under ``root``, their rows in ``database_path``."""

    def __init__(self, database_path: Path, root: Path) -> None:
        self.database_path = database_path
        self.root = root

    def id_for(self, url: str) -> str | None:
        """The stored picture id for ``url``, or ``None``.

        A row whose file has gone answers ``None``: the next save of
        the address repairs it instead of the card carrying an id
        that answers 404 for ever.
        """
        initialize_database(self.database_path)
        with closing(connect_existing(self.database_path)) as db:
            row = db.execute(
                "SELECT id, file FROM media WHERE url_hash = ?", (_url_hash(url),)
            ).fetchone()
        if row is None:
            return None
        key, name = cast("tuple[str, str]", row)
        if not _is_file_name(name) or not (self.root / name).is_file():
            return None
        return key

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
        record = MediaRecord(*values)
        if not _is_file_name(record.file) or record.media_type not in MEDIA_TYPES:
            return None
        return record

    def path(self, record: MediaRecord) -> Path:
        """Where the bytes of ``record`` live."""
        return self.root / record.file

    def save(self, url: str, data: bytes, media_type: str, now: datetime) -> str:
        """Store ``data`` as the picture for ``url`` and return its id.

        The same address answers the same id, so a second card
        pointing at a fetched picture costs no file and no row. A row
        whose file has gone is rewritten under its own id.
        """
        if media_type not in MEDIA_TYPES:
            raise ValueError(f"not a picture media type: {media_type}")
        if not 0 < len(data) <= MAX_PICTURE_BYTES:
            raise ValueError(f"picture of {len(data)} bytes is out of bounds")
        url_hash = _url_hash(url)
        initialize_database(self.database_path)
        private_directory(self.root.parent, "artifacts")
        private_directory(self.root, "media")
        temporary = self._write(data)
        evicted: list[Path] = []
        try:
            with closing(connect_existing(self.database_path)) as db, db:
                row = db.execute(
                    "SELECT id, file FROM media WHERE url_hash = ?", (url_hash,)
                ).fetchone()
                if row is not None:
                    key, name = cast("tuple[str, str]", row)
                    if _is_file_name(name) and (self.root / name).is_file():
                        return key
                    # The file is gone: write it again under the same
                    # id, so cards already carrying it heal.
                    name = str(uuid4())
                    db.execute(
                        "UPDATE media SET file = ?, media_type = ?, byte_size = ?,"
                        " sha256 = ?, fetched_at = ? WHERE id = ?",
                        (
                            name,
                            media_type,
                            len(data),
                            sha256(data).hexdigest(),
                            now.isoformat(),
                            key,
                        ),
                    )
                    temporary.replace(self.root / name)
                    evicted = _evict(db, self.root)
                    for path in evicted:
                        path.unlink(missing_ok=True)
                    return key
                key = str(uuid4())
                name = str(uuid4())
                db.execute(
                    "INSERT INTO media"
                    " (id, url_hash, file, media_type, byte_size, sha256, fetched_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        key,
                        url_hash,
                        name,
                        media_type,
                        len(data),
                        sha256(data).hexdigest(),
                        now.isoformat(),
                    ),
                )
                temporary.replace(self.root / name)
                evicted = _evict(db, self.root)
        except sqlite3.IntegrityError:
            # Another card stored the same address between the read
            # and the write; answer its id only when its row is there.
            existing = self.id_for(url)
            if existing is None:
                raise
            return existing
        finally:
            temporary.unlink(missing_ok=True)
            self._sweep()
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

    def _sweep(self) -> None:
        """Delete old files no row names, so the cap bounds the disk.

        A crash between the rename and the commit, or between an
        eviction's commit and its unlink, leaves such a file; the age
        bound keeps a save in flight safe.
        """
        try:
            with closing(connect_existing(self.database_path)) as db:
                named = {str(row[0]) for row in db.execute("SELECT file FROM media").fetchall()}
            deadline = time.time() - ORPHAN_AGE_SECONDS
            for entry in self.root.iterdir():
                if entry.name in named or not entry.is_file():
                    continue
                if entry.stat().st_mtime < deadline:
                    entry.unlink(missing_ok=True)
        except (OSError, sqlite3.Error):
            # Sweeping is housekeeping; a save never fails for it.
            return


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
        if _is_file_name(str(name)):
            removed.append(root / str(name))
    return removed
