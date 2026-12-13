"""The 24 h undo journal for file overwrites and edits (task 322).

Before ``file_write`` replaces a file or ``file_edit`` changes one, the bytes
it held are kept here, in the data dir (which the file tools themselves
refuse). ``file_undo`` puts the newest kept copy of a path back and drops
that copy, so a second undo goes one change further back. A copy older
than :data:`KEEP_FOR` is pruned on the next record or undo, and at most
:data:`MAX_ENTRIES` copies are kept. Copies are private (0o600 in a 0o700
folder): they are the owner's file contents.

The pure rules (what is expired, which copy is newest for a path) are
functions; :class:`UndoJournal` is the thin adapter over the folder.
"""

import logging
import os
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

#: How long a kept copy can be undone.
KEEP_FOR = timedelta(hours=24)
#: The most copies kept at once; the oldest go first.
MAX_ENTRIES = 200
JOURNAL_DIR_NAME = "file-undo"

logger = logging.getLogger(__name__)


class _Meta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    saved_at: str
    size: int


@dataclass(frozen=True, slots=True)
class JournalEntry:
    """One kept copy: which file it was, when it was kept, how many bytes."""

    entry_id: str
    path: str
    saved_at: datetime
    size: int


def expired(entries: Sequence[JournalEntry], now: datetime) -> tuple[JournalEntry, ...]:
    """The entries to prune: older than :data:`KEEP_FOR`, or past :data:`MAX_ENTRIES`."""
    old = [entry for entry in entries if now - entry.saved_at > KEEP_FOR]
    kept = sorted(
        (entry for entry in entries if entry not in old),
        key=lambda entry: entry.saved_at,
        reverse=True,
    )
    return (*old, *kept[MAX_ENTRIES:])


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
    """The journal folder: one ``<id>.json`` and one ``<id>.bin`` per kept copy."""

    def __init__(self, directory: Path, now: Callable[[], datetime]) -> None:
        self._directory = directory
        self._now = now

    def record(self, path: Path, previous: bytes) -> None:
        """Keep ``previous`` as the bytes ``path`` held before a change. Blocking.

        It raises when the copy cannot be stored; the caller then leaves the
        file unchanged.
        """
        self._prune()
        now = self._now()
        entry_id = f"{now.strftime('%Y%m%dT%H%M%S%f')}-{secrets.token_hex(4)}"
        meta = _Meta(path=str(path), saved_at=now.isoformat(), size=len(previous))
        self._write(f"{entry_id}.bin", previous)
        self._write(f"{entry_id}.json", meta.model_dump_json().encode("utf-8"))

    def newest(self, path: Path) -> JournalEntry | None:
        """The newest copy of ``path`` that can still be undone. Blocking."""
        self._prune()
        return newest_for(self._entries(), path, self._now())

    def content(self, entry: JournalEntry) -> bytes:
        return (self._directory / f"{entry.entry_id}.bin").read_bytes()

    def drop(self, entry: JournalEntry) -> None:
        for suffix in (".json", ".bin"):
            (self._directory / f"{entry.entry_id}{suffix}").unlink(missing_ok=True)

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
                meta_path.unlink(missing_ok=True)
                (meta_path.with_suffix(".bin")).unlink(missing_ok=True)
                continue
            found.append(JournalEntry(meta_path.stem, meta.path, saved_at, meta.size))
        return tuple(found)

    def _prune(self) -> None:
        for entry in expired(self._entries(), self._now()):
            self.drop(entry)
