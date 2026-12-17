"""SQLite-backed attachment storage shared by the upload routes and the runs.

One row per stored file: id, conversation, the message that claimed it (null
until then), kind, original name, stored media type, size, the hash of the
bytes as uploaded, image dimensions and when it arrived. Files are flat:
``attachments/<id>``, never built from a request field.
"""

import sqlite3
from collections.abc import Generator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.attachments.limits import (
    MAX_CONCURRENT_UPLOADS_PER_DEVICE,
    MAX_PER_MESSAGE,
    MAX_STORED_BYTES,
    MAX_UPLOADS_PER_HOUR,
    UNCLAIMED_MAX_AGE_SECONDS,
)
from maxd.attachments.message_limits import check_message_totals
from maxd.attachments.records import AttachmentKind, AttachmentRecord, PreparedAttachment
from maxd.attachments.thumbnails import clear_thumbnails, remove_orphan_thumbnails
from maxd.store.attachment_files import UploadGate, UploadSlot, publish_bytes, remove_orphans
from maxd.store.db import connect_existing

type StoreResult = Literal["created", "replayed", "conflict"]
type DeleteResult = Literal["deleted", "missing", "claimed"]

#: A message's files in the order its send listed them (task 760); rows
#: without a position (claimed before it, or drawn by a run) in upload order.
CLAIM_ORDER = "claim_position, created_at, id"

#: One row's columns, in the order the dataclass reads them.
_FIELDS = (
    "id, conversation_id, message_id, kind, name, media_type, byte_size, sha256,"
    " width, height, page_count, created_at"
)

type _Row = tuple[
    str,
    str,
    str | None,
    AttachmentKind,
    str,
    str,
    int,
    str,
    int | None,
    int | None,
    int | None,
    str,
]


class AttachmentRateLimited(Exception):
    """The device already made its hour's uploads."""


class AttachmentCapacity(Exception):
    """The stored attachments reached the data dir's quota."""

    def __init__(self, stored_bytes: int, limit: int) -> None:
        super().__init__("attachment quota reached")
        self.stored_bytes = stored_bytes
        self.limit = limit


class AttachmentUnavailable(Exception):
    """An id is unknown, belongs to another chat, or a message already claimed it."""


class ConversationMissing(Exception):
    """The upload names a conversation this store does not have."""


def _record(row: _Row) -> AttachmentRecord:
    return AttachmentRecord(*row)


def _find(db: sqlite3.Connection, key: str) -> tuple[str, int, str] | None:
    """The stored hash, size and conversation of an id, when it exists."""
    return cast(
        "tuple[str, int, str] | None",
        db.execute(
            "SELECT sha256, byte_size, conversation_id FROM attachments WHERE id = ?", (key,)
        ).fetchone(),
    )


def _stored_bytes(db: sqlite3.Connection) -> int:
    return cast(
        int, db.execute("SELECT coalesce(sum(byte_size), 0) FROM attachments").fetchone()[0]
    )


def _require_rate(db: sqlite3.Connection, device_id: int, now: datetime) -> None:
    count = cast(
        int,
        db.execute(
            "SELECT count(*) FROM attachment_admissions WHERE device_id = ? AND received_at > ?",
            (device_id, now.timestamp() - 3600),
        ).fetchone()[0],
    )
    if count >= MAX_UPLOADS_PER_HOUR:
        raise AttachmentRateLimited


def _require_conversation(db: sqlite3.Connection, conversation_id: str) -> None:
    if (
        db.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        is None
    ):
        raise ConversationMissing


def unclaimed_rows(
    db: sqlite3.Connection, conversation_id: str, ids: Sequence[str]
) -> list[AttachmentRecord]:
    """The rows these ids name, all unclaimed and all of this chat.

    Raises :class:`AttachmentUnavailable` when any id is unknown, already
    claimed, belongs to another conversation or was drawn by a run (task 331), and the errors of
    :func:`check_message_totals` when the files together are over a
    per-message total. Meant to run inside the transaction that claims them,
    so the check and the claim cannot be separated by another writer.
    """
    if len(ids) > MAX_PER_MESSAGE or len(set(ids)) != len(ids):
        raise AttachmentUnavailable
    rows: list[AttachmentRecord] = []
    for key in ids:
        found = cast(
            "_Row | None",
            db.execute(
                f"SELECT {_FIELDS} FROM attachments WHERE id = ? AND message_id IS NULL"
                " AND conversation_id = ? AND run_id IS NULL",
                (key, conversation_id),
            ).fetchone(),
        )
        if found is None:
            raise AttachmentUnavailable
        rows.append(_record(found))
    check_message_totals(rows)
    return rows


def claim_rows(db: sqlite3.Connection, message_id: str, ids: Sequence[str]) -> None:
    """Bind the ids to their message in ``ids`` order (task 760); raises on a lost race."""
    for position, key in enumerate(ids):
        claimed = db.execute(
            "UPDATE attachments SET message_id = ?, claim_position = ? WHERE id = ?"
            " AND message_id IS NULL AND run_id IS NULL",
            (message_id, position, key),
        )
        if claimed.rowcount != 1:
            raise AttachmentUnavailable


def claimed_ids(db: sqlite3.Connection, message_id: str) -> tuple[str, ...]:
    """The ids a message claimed, in the order its send listed them."""
    rows = cast(
        "list[tuple[str]]",
        db.execute(
            f"SELECT id FROM attachments WHERE message_id = ? ORDER BY {CLAIM_ORDER}",
            (message_id,),
        ).fetchall(),
    )
    return tuple(row[0] for row in rows)


@dataclass(frozen=True, slots=True)
class AttachmentStore:
    """Attachment files under ``root``, their rows in ``database_path``."""

    database_path: Path
    root: Path
    #: The uploads in flight through this store (task 646). Only the
    #: upload routes' store admits, so only its gate ever fills; a
    #: store built to read carries an empty one.
    gate: UploadGate = field(default_factory=UploadGate, compare=False, repr=False)

    @contextmanager
    def _writer(self) -> Generator[sqlite3.Connection]:
        with closing(connect_existing(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def path(self, key: str) -> Path:
        """Where the file for ``key`` lives; the name never comes from a request."""
        return self.root / key

    def admit(self, key: str, conversation_id: str, device_id: int, now: datetime) -> UploadSlot:
        """Refuse an upload before its body is read: chat, rate, bounds, quota.

        Every admitted upload counts against the device's hour, whether it is
        later refused, replayed or stored, so a client cannot loop full-size
        bodies the engine streams, parses and refuses without limit. The
        returned slot is held until the upload settles: it bounds how many
        uploads one device has in flight and counts their staged bytes
        toward the quota, so parallel uploads cannot each stage a whole
        video past a quota only the create step used to check (task 646).
        """
        with self._writer() as db:
            _require_conversation(db, conversation_id)
            _require_rate(db, device_id, now)
            db.execute(
                "DELETE FROM attachment_admissions WHERE received_at <= ?",
                (now.timestamp() - 3600,),
            )
            db.execute(
                "INSERT INTO attachment_admissions (device_id, received_at) VALUES (?, ?)",
                (device_id, now.timestamp()),
            )
            slot = self.gate.acquire(device_id, MAX_CONCURRENT_UPLOADS_PER_DEVICE)
            if slot is None:
                raise AttachmentRateLimited
            try:
                if _find(db, key) is not None:
                    slot.replay = True
                    return slot
                held = _stored_bytes(db) + self.gate.staged_bytes
                if held >= MAX_STORED_BYTES:
                    raise AttachmentCapacity(held, MAX_STORED_BYTES)
            except BaseException:
                slot.close()
                raise
            return slot

    def require_staged_within_quota(self, slot: UploadSlot) -> None:
        """Refuse a streaming upload once held bytes pass the quota.

        Stored plus every in-flight upload's staged bytes: admission
        counted what was staged then, and this is the same sum while
        bodies arrive, so the disk a parallel burst can claim is the
        quota plus the check interval, not a video per upload. A
        replay is exempt, as at admission.
        """
        if slot.replay:
            return
        with closing(connect_existing(self.database_path)) as db:
            held = _stored_bytes(db) + slot.staged_bytes
        if held > MAX_STORED_BYTES:
            raise AttachmentCapacity(held, MAX_STORED_BYTES)

    def create(self, upload: PreparedAttachment, now: datetime) -> StoreResult:
        """Store the validated bytes and their row in one writer transaction.

        The bytes are already synced under a temporary name — written from
        memory, or the staged file itself for a video — so the lock only
        holds the lookup, the insert and the rename. The temporary is
        unlinked afterwards whatever the outcome: after a rename that is
        a no-op, and a conflict, a replay or a refusal leaves no copy.
        """
        if upload.data is not None:
            temporary = publish_bytes(self.root, upload.data)
        elif upload.staged_path is not None:
            temporary = upload.staged_path
        else:
            raise ValueError("a prepared attachment carries no bytes")
        try:
            with self._writer() as db:
                return self._create_locked(db, upload, now, temporary)
        finally:
            temporary.unlink(missing_ok=True)

    def _create_locked(
        self,
        db: sqlite3.Connection,
        upload: PreparedAttachment,
        now: datetime,
        temporary: Path,
    ) -> StoreResult:
        existing = _find(db, upload.key)
        if existing is not None:
            digest, _size, conversation_id = existing
            # The id belongs to the chat that first uploaded it: a repeat with
            # other bytes, or from another chat, is not the same upload.
            if digest != upload.raw_sha256 or conversation_id != upload.conversation_id:
                return "conflict"
            if not self.path(upload.key).is_file():
                temporary.replace(self.path(upload.key))
            return "replayed"
        # The chat may have been deleted while the body streamed.
        _require_conversation(db, upload.conversation_id)
        stored = _stored_bytes(db)
        if stored + upload.byte_size > MAX_STORED_BYTES:
            raise AttachmentCapacity(stored, MAX_STORED_BYTES)
        db.execute(
            f"INSERT INTO attachments ({_FIELDS}) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                upload.key,
                upload.conversation_id,
                upload.kind,
                upload.name,
                upload.media_type,
                upload.byte_size,
                upload.raw_sha256,
                upload.width,
                upload.height,
                upload.page_count,
                now.isoformat(),
            ),
        )
        temporary.replace(self.path(upload.key))
        return "created"

    def get(self, key: str) -> AttachmentRecord | None:
        with closing(connect_existing(self.database_path)) as db:
            found = cast(
                "_Row | None",
                db.execute(f"SELECT {_FIELDS} FROM attachments WHERE id = ?", (key,)).fetchone(),
            )
        return None if found is None else _record(found)

    def claimable(self, conversation_id: str, ids: Sequence[str]) -> list[AttachmentRecord]:
        """The uploads these ids name, before a message claims them."""
        with closing(connect_existing(self.database_path)) as db:
            return unclaimed_rows(db, conversation_id, ids)

    def by_message(self, conversation_id: str) -> dict[str, list[AttachmentRecord]]:
        """Every claimed attachment of a chat, grouped by message id."""
        with closing(connect_existing(self.database_path)) as db:
            rows = cast(
                "list[_Row]",
                db.execute(
                    f"SELECT {_FIELDS} FROM attachments WHERE conversation_id = ?"
                    f" AND message_id IS NOT NULL ORDER BY {CLAIM_ORDER}",
                    (conversation_id,),
                ).fetchall(),
            )
        grouped: dict[str, list[AttachmentRecord]] = {}
        for row in rows:
            record = _record(row)
            if record.message_id is not None:
                grouped.setdefault(record.message_id, []).append(record)
        return grouped

    def delete(self, key: str) -> DeleteResult:
        """Remove an upload no message claims; a claimed one answers 409."""
        with self._writer() as db:
            # A picture a run drew is not the device's to delete before its
            # reply claims it, so it reads as missing (review-526-r1).
            found = db.execute(
                "SELECT id, message_id FROM attachments WHERE id = ? AND run_id IS NULL", (key,)
            ).fetchone()
            if found is None:
                return "missing"
            if found[1] is not None:
                return "claimed"
            # The unlink path is built from the stored row's id, never
            # from the raw request parameter (the #375 review).
            db.execute("DELETE FROM attachments WHERE id = ? AND message_id IS NULL", (found[0],))
            self.path(found[0]).unlink(missing_ok=True)
            clear_thumbnails(self.root, found[0])
        return "deleted"

    def sweep(self, now: float) -> tuple[int, int, int]:
        """Delete stale unclaimed uploads, fileless unclaimed rows and orphan files.

        A claimed row is never deleted, even without its file: after a restore
        that left the attachments directory behind, the message still lists
        the file it carried, its read answers 404 and its run sends a stub.
        A picture drawn by a run still in flight is never stale. Returns how
        many rows went for being unclaimed, how many for having
        lost their file, and how many files went without a row.
        """
        if not self.root.is_dir():
            return (0, 0, 0)
        cutoff = datetime.fromtimestamp(now - UNCLAIMED_MAX_AGE_SECONDS, UTC).isoformat()
        with self._writer() as db:
            stale = _keys(db.execute(f"SELECT id FROM attachments {_STALE}", (cutoff,)).fetchall())
            db.execute(f"DELETE FROM attachments {_STALE}", (cutoff,))
            fileless = [
                key
                for key in _keys(
                    db.execute("SELECT id FROM attachments WHERE message_id IS NULL").fetchall()
                )
                if not self.path(key).is_file()
            ]
            for key in fileless:
                db.execute("DELETE FROM attachments WHERE id = ? AND message_id IS NULL", (key,))
            for key in stale | set(fileless):
                clear_thumbnails(self.root, key)
            known = _keys(db.execute("SELECT id FROM attachments").fetchall())
            removed = remove_orphans(self.root, known, now)
            removed += remove_orphan_thumbnails(self.root, known)
        return (len(stale), len(fileless), removed)


#: Unclaimed rows past the cutoff. A picture drawn by a run still in flight
#: (one waiting a day on an approval) waits for its reply (review-526-r1).
_STALE = (
    "WHERE message_id IS NULL AND created_at <= ? AND (run_id IS NULL OR run_id NOT IN"
    " (SELECT id FROM runs WHERE status IN ('queued', 'running')))"
)


def _keys(rows: Sequence[tuple[object, ...]]) -> set[str]:
    return {cast(str, row[0]) for row in rows}
