"""Private attachment storage: staged before the writer lock, published inside it.

An upload is streamed to a temporary file in the attachments directory and
hashed as it arrives, so the engine never trusts ``Content-Length`` and never
holds a whole body in memory before it knows the body is allowed. The
validated bytes are written to a second temporary file, and only a rename
inside the store's writer transaction makes the file visible under its id.
"""

import hashlib
import os
import tempfile
from pathlib import Path
from uuid import UUID

from maxd.private_data import private_directory

#: A staged file this old was left by a crashed writer; live writers hold
#: theirs for one request at most.
ABANDONED_STAGE_SECONDS = 600

_STAGE_PATTERN = ".attachment-*.tmp"


class UploadTooLarge(Exception):
    """The streamed body passed the limit for its kind."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"attachment upload is larger than {limit} bytes")
        self.limit = limit


class StagedUpload:
    """One upload's temporary file, its running hash and its size."""

    def __init__(self, root: Path, limit: int) -> None:
        private_directory(root, "attachments")
        handle, name = tempfile.mkstemp(prefix=".attachment-", suffix=".tmp", dir=root)
        os.fchmod(handle, 0o600)
        self._file = os.fdopen(handle, "w+b")
        self._path = Path(name)
        self._limit = limit
        self._hash = hashlib.sha256()
        self._size = 0

    def write(self, chunk: bytes) -> None:
        """Append one chunk, refusing the whole upload once it passes the limit."""
        self._size += len(chunk)
        if self._size > self._limit:
            raise UploadTooLarge(self._limit)
        self._hash.update(chunk)
        self._file.write(chunk)

    @property
    def byte_size(self) -> int:
        return self._size

    @property
    def sha256(self) -> str:
        """The digest of the bytes as they arrived, for the replay check."""
        return self._hash.hexdigest()

    def finish(self) -> bytes:
        """Sync the staged file, then read it back for validation.

        The bytes are read through the descriptor that wrote them, never by
        path: a client stalled past :data:`ABANDONED_STAGE_SECONDS` may have
        had the sweep unlink its stage, and the open file still holds them.
        """
        self._file.flush()
        os.fsync(self._file.fileno())
        self._file.seek(0)
        data = self._file.read()
        self._file.close()
        return data

    def discard(self) -> None:
        """Drop the staged file, whether or not it was finished."""
        if not self._file.closed:
            self._file.close()
        self._path.unlink(missing_ok=True)


def publish_bytes(root: Path, data: bytes) -> Path:
    """Write ``data`` to a synced temporary file and return it, ready to rename.

    The caller renames it inside the store's writer transaction, so a reader
    never sees a half-written file under an id.
    """
    private_directory(root, "attachments")
    handle, name = tempfile.mkstemp(prefix=".attachment-", suffix=".tmp", dir=root)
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


def remove_orphans(root: Path, known_ids: set[str], now: float) -> int:
    """Delete stored files no row names, and stages a crash left behind.

    Called inside the store's writer transaction, so no writer publishes or
    unlinks a stored file at the same time and an id without a row is really
    gone. Uploads stage outside that lock: a stage untouched for
    :data:`ABANDONED_STAGE_SECONDS` is deleted even if a stalled client still
    holds it open, and that upload reads its bytes back through its own
    descriptor (:meth:`StagedUpload.finish`).
    """
    if not root.is_dir():
        return 0
    if root.is_symlink():
        raise OSError("Attachments directory must not be a symlink")
    removed = 0
    for path in root.glob(_STAGE_PATTERN):
        try:
            modified = path.stat().st_mtime
        except FileNotFoundError:
            continue
        if now - modified > ABANDONED_STAGE_SECONDS:
            path.unlink(missing_ok=True)
            removed += 1
    for path in root.iterdir():
        if path.is_symlink() or path.name in {".", ".."}:
            continue
        try:
            key = UUID(path.name)
        except ValueError:
            continue
        if key.version == 4 and str(key) == path.name and path.name not in known_ids:
            path.unlink(missing_ok=True)
            removed += 1
    return removed
