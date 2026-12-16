"""The 24 h undo journal for file overwrites and edits (task 322).

Before ``file_write`` replaces a file or ``file_edit`` changes one, the bytes
it held are kept here, in the data dir (which the file tools themselves
refuse), with the SHA-256 of the bytes Max put in their place. ``file_undo``
puts the newest kept copy of a path back and drops that copy, so a second
undo goes one change further back; it refuses when the file no longer holds
what Max wrote, so an edit made since is never lost.

A copy older than :data:`KEEP_FOR` is pruned on the next record or undo, and
at most :data:`MAX_ENTRIES` copies and :data:`MAX_TOTAL_BYTES` bytes are kept,
the oldest going first. Each copy is a ``.bin`` written first and a ``.json``
written last, so a copy counts only once both are whole; a ``.bin`` left
without its ``.json`` for :data:`ORPHAN_AFTER` is pruned. Copies are private
(0o600 in a 0o700 folder): they are the owner's file contents.

The pure rules (what is expired, which copy is newest, which ``.bin`` is an
orphan) are functions; :class:`UndoJournal` is the thin adapter.
"""

import hashlib
import logging
import os
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

#: How long a kept copy can be undone.
KEEP_FOR = timedelta(hours=24)
#: The most copies kept at once; the oldest go first.
MAX_ENTRIES = 200
#: The most bytes kept at once, all copies together; the oldest go first.
MAX_TOTAL_BYTES = 256 * 1024 * 1024
#: How old a ``.bin`` with no ``.json`` must be before it is pruned: a
#: record in progress writes its ``.json`` well within this.
ORPHAN_AFTER = timedelta(minutes=10)
JOURNAL_DIR_NAME = "file-undo"

logger = logging.getLogger(__name__)


class JournalDamaged(ValueError):
    """A kept copy is not the size its record says; it is not restored."""


class _Meta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    saved_at: str
    size: int
    #: SHA-256 of the bytes Max put in the file's place.
    after_sha256: str
    #: Whether the kept bytes came from a file marked as written by a
    #: tainted conversation (``maxd.store.file_taint``).
    before_marked: bool


@dataclass(frozen=True, slots=True)
class JournalEntry:
    """One kept copy: which file, when, how many bytes, and what Max wrote over it."""

    entry_id: str
    path: str
    saved_at: datetime
    size: int
    after_sha256: str
    before_marked: bool


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def expired(
    entries: Sequence[JournalEntry], now: datetime, incoming: int | None
) -> tuple[JournalEntry, ...]:
    """The entries to prune: past :data:`KEEP_FOR`, or past the count or byte cap
    once ``incoming`` (the size of a copy about to be kept, or None) is counted."""
    old = [entry for entry in entries if now - entry.saved_at > KEEP_FOR]
    kept = sorted(
        (entry for entry in entries if entry not in old),
        key=lambda entry: entry.saved_at,
        reverse=True,
    )
    total = incoming or 0
    within_cap: list[JournalEntry] = []
    for entry in kept[: MAX_ENTRIES - (0 if incoming is None else 1)]:
        total += entry.size
        if total > MAX_TOTAL_BYTES:
            break
        within_cap.append(entry)
    return (*old, *(entry for entry in kept if entry not in within_cap))


def orphans(bins: Mapping[str, datetime], metas: frozenset[str], now: datetime) -> tuple[str, ...]:
    """The ``.bin`` stems with no ``.json`` that are older than :data:`ORPHAN_AFTER`."""
    return tuple(
        stem
        for stem, modified in bins.items()
        if stem not in metas and now - modified > ORPHAN_AFTER
    )


def newest_for(entries: Sequence[JournalEntry], path: Path, now: datetime) -> JournalEntry | None:
    """The newest copy of ``path`` still within :data:`KEEP_FOR`, letter case aside."""
    wanted = str(path).casefold()
    found = [
        entry
        for entry in entries
        if entry.path.casefold() == wanted and now - entry.saved_at <= KEEP_FOR
    ]
    return max(found, key=lambda entry: entry.saved_at, default=None)


class UndoJournal:
    """The journal folder: one ``<id>.bin`` and one ``<id>.json`` per kept copy."""

    def __init__(self, directory: Path, now: Callable[[], datetime]) -> None:
        self._directory = directory
        self._now = now

    def record(self, path: Path, previous: bytes, after: bytes, before_marked: bool) -> None:
        """Keep ``previous`` as the bytes ``path`` held before Max wrote ``after``. Blocking.

        It raises when the copy cannot be stored; the caller then leaves the
        file unchanged.
        """
        self._prune(len(previous))
        now = self._now()
        entry_id = f"{now.strftime('%Y%m%dT%H%M%S%f')}-{secrets.token_hex(4)}"
        meta = _Meta(
            path=str(path),
            saved_at=now.isoformat(),
            size=len(previous),
            after_sha256=digest(after),
            before_marked=before_marked,
        )
        self._write(f"{entry_id}.bin", previous)
        self._write(f"{entry_id}.json", meta.model_dump_json().encode("utf-8"))

    def newest(self, path: Path) -> JournalEntry | None:
        """The newest copy of ``path`` that can still be undone. Blocking."""
        self._prune(None)
        return newest_for(self._entries(), path, self._now())

    def content(self, entry: JournalEntry) -> bytes:
        """The kept bytes; :class:`JournalDamaged` when they are not ``entry.size`` long."""
        data = (self._directory / f"{entry.entry_id}.bin").read_bytes()
        if len(data) != entry.size:
            raise JournalDamaged(
                f"The kept copy of {entry.path} is damaged ({len(data)} of {entry.size} bytes), "
                "so it is not put back."
            )
        return data

    def drop(self, entry: JournalEntry) -> None:
        self._drop(entry.entry_id)

    def _drop(self, entry_id: str) -> None:
        # The .json goes first: a .bin without one no longer counts as a copy.
        for suffix in (".json", ".bin"):
            (self._directory / f"{entry_id}{suffix}").unlink(missing_ok=True)

    def _write(self, name: str, data: bytes) -> None:
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(
            self._directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)

    def _entries(self) -> tuple[JournalEntry, ...]:
        if not self._directory.is_dir():
            return ()
        found: list[JournalEntry] = []
        for meta_path in self._directory.glob("*.json"):
            try:
                meta = _Meta.model_validate_json(meta_path.read_bytes())
                saved_at = datetime.fromisoformat(meta.saved_at)
            except (ValidationError, ValueError):
                # An unreadable entry cannot be undone; it is pruned, not guessed at.
                logger.warning("file_undo_entry_unreadable", extra={"entry": meta_path.stem})
                self._drop(meta_path.stem)
                continue
            found.append(
                JournalEntry(
                    meta_path.stem,
                    meta.path,
                    saved_at,
                    meta.size,
                    meta.after_sha256,
                    meta.before_marked,
                )
            )
        return tuple(found)

    def _bins(self) -> dict[str, datetime]:
        if not self._directory.is_dir():
            return {}
        zone = self._now().tzinfo
        found: dict[str, datetime] = {}
        for path in self._directory.glob("*.bin"):
            try:
                modified = path.stat().st_mtime
            except FileNotFoundError:
                # Dropped by another call since the listing: nothing to prune.
                continue
            found[path.stem] = datetime.fromtimestamp(modified, zone)
        return found

    def _prune(self, incoming: int | None) -> None:
        entries = self._entries()
        for entry in expired(entries, self._now(), incoming):
            self.drop(entry)
        metas = frozenset(entry.entry_id for entry in entries)
        for stem in orphans(self._bins(), metas, self._now()):
            (self._directory / f"{stem}.bin").unlink(missing_ok=True)
