"""Private attachment storage: staged before the writer lock, published inside it.

An upload is streamed to a temporary file in the attachments directory and
hashed as it arrives, so the engine never trusts ``Content-Length`` and never
holds a whole body in memory before it knows the body is allowed. A video
stays on disk end to end: validation reads its first bytes, then the staged
file itself is published and only a rename inside the store's writer
transaction makes it visible under its id. A kind validation holds in
memory is written to a second temporary file and renamed the same way.
"""

import hashlib
import os
import tempfile
import threading
from pathlib import Path
from uuid import UUID

from maxd.private_data import private_directory

#: A staged file this old was left by a crashed writer; live writers hold
#: theirs for one request at most.
ABANDONED_STAGE_SECONDS = 600

_STAGE_PATTERN = ".attachment-*.tmp"

#: Chunk size when a staged file whose name the sweep took is copied to a
#: fresh temporary file: bounded, whatever the body's size.
_COPY_CHUNK_BYTES = 1024 * 1024


def _new_temp(root: Path) -> tuple[int, Path]:
    """A private temporary file in ``root``, as a descriptor and its path."""
    private_directory(root, "attachments")
    handle, name = tempfile.mkstemp(prefix=".attachment-", suffix=".tmp", dir=root)
    os.fchmod(handle, 0o600)
    return handle, Path(name)


class UploadGate:
    """The uploads in flight: a per-device count and their staged bytes.

    Admission alone cannot bound the disk: every parallel upload
    passes the stored-bytes quota before any of them creates a row,
    so each stages up to a whole video first (task 646). The gate is
    the in-flight half of the quota — a device may hold only so many
    uploads at once, and the bytes they have staged count toward the
    quota beside the stored ones. In memory on purpose: an upload
    lives for one request in this process, so a crash ends both the
    uploads and their accounting, and the sweep takes the files.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[int, int] = {}
        self._staged_bytes = 0

    @property
    def staged_bytes(self) -> int:
        """Bytes every in-flight upload has staged so far."""
        with self._lock:
            return self._staged_bytes

    def acquire(self, device_id: int, bound: int) -> "UploadSlot | None":
        """One upload's place, or None when the device is at ``bound``."""
        with self._lock:
            if self._counts.get(device_id, 0) >= bound:
                return None
            self._counts[device_id] = self._counts.get(device_id, 0) + 1
        return UploadSlot(self, device_id)

    def add(self, slot: "UploadSlot", count: int) -> None:
        with self._lock:
            slot.bytes += count
            self._staged_bytes += count

    def release(self, slot: "UploadSlot") -> None:
        with self._lock:
            self._staged_bytes -= slot.bytes
            remaining = self._counts.get(slot.device_id, 1) - 1
            if remaining > 0:
                self._counts[slot.device_id] = remaining
            else:
                self._counts.pop(slot.device_id, None)


class UploadSlot:
    """One admitted upload's place in the gate, held until it settles.

    ``replay`` marks an id already stored: its staged copy is a
    duplicate the create step may not even keep, so it holds a
    concurrency place but is not refused by the quota it already
    passed once. ``close`` is idempotent; closing returns the place
    and takes the upload's bytes out of the staged total.
    """

    def __init__(self, gate: UploadGate, device_id: int) -> None:
        self._gate = gate
        self.device_id = device_id
        self.bytes = 0
        self.replay = False
        self._closed = False

    @property
    def staged_bytes(self) -> int:
        """Bytes every in-flight upload has staged, this one included."""
        return self._gate.staged_bytes

    def add(self, count: int) -> None:
        """Count ``count`` more staged bytes against the quota."""
        self._gate.add(self, count)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._gate.release(self)


class UploadTooLarge(Exception):
    """The streamed body passed the limit for its kind."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"attachment upload is larger than {limit} bytes")
        self.limit = limit


class StagedUpload:
    """One upload's temporary file, its running hash and its size."""

    def __init__(self, root: Path, limit: int) -> None:
        handle, self._path = _new_temp(root)
        self._root = root
        self._file = os.fdopen(handle, "w+b")
        self._limit = limit
        self._hash = hashlib.sha256()
        self._size = 0
        self._published: Path | None = None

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

    def prefix(self, size: int) -> bytes:
        """The first ``size`` bytes, read through the writing descriptor.

        Never by path: a client stalled past
        :data:`ABANDONED_STAGE_SECONDS` may have had the sweep unlink its
        stage, and the open file still holds the bytes.
        """
        self._file.flush()
        self._file.seek(0)
        head = self._file.read(size)
        self._file.seek(0, os.SEEK_END)
        return head

    def read_all(self) -> bytes:
        """The whole body, through the descriptor as in :meth:`prefix`.

        Only for a kind whose limit already bounds the body; a video is
        published file-to-file and never read this way.
        """
        self._file.flush()
        self._file.seek(0)
        data = self._file.read()
        self._file.close()
        return data

    def publish(self) -> Path:
        """Hand the staged file over as a synced temporary, ready to rename.

        Normally the staged file itself: it is synced, closed and renamed
        by the store, so a 200 MiB video is never copied or read. When
        the sweep unlinked the stage under a stalled client (or another
        file took its name), the bytes survive only in the open
        descriptor, so they are copied chunk by chunk to a fresh
        temporary file instead. Either way the returned path is the
        caller's to rename or unlink; :meth:`discard` leaves it alone.
        """
        self._file.flush()
        os.fsync(self._file.fileno())
        if self._stage_is_ours():
            self._file.close()
            self._published = self._path
            return self._path
        handle, path = _new_temp(self._root)
        try:
            with os.fdopen(handle, "wb") as copy:
                self._file.seek(0)
                while chunk := self._file.read(_COPY_CHUNK_BYTES):
                    copy.write(chunk)
                copy.flush()
                os.fsync(copy.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        finally:
            self._file.close()
        self._published = path
        return path

    def _stage_is_ours(self) -> bool:
        """The staged name still names the file the descriptor holds."""
        try:
            named = self._path.stat()
        except FileNotFoundError:
            return False
        held = os.fstat(self._file.fileno())
        return (named.st_dev, named.st_ino) == (held.st_dev, held.st_ino)

    def discard(self) -> None:
        """Drop the staged file, unless :meth:`publish` handed it over."""
        if not self._file.closed:
            self._file.close()
        if self._published != self._path:
            self._path.unlink(missing_ok=True)


def publish_bytes(root: Path, data: bytes) -> Path:
    """Write ``data`` to a synced temporary file and return it, ready to rename.

    The caller renames it inside the store's writer transaction, so a reader
    never sees a half-written file under an id.
    """
    handle, path = _new_temp(root)
    try:
        with os.fdopen(handle, "wb") as file:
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
    holds it open, and that upload reads or copies its bytes back through
    its own descriptor (:meth:`StagedUpload.publish`).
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
