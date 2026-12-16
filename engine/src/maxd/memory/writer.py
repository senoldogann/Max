"""The one write path for MEMORY.md entries and owner saves.

Every writer — the chat ``memory_edit`` tool, the ``memory_append``
alias, the owner's editor, the tidy rewrite — ends here, under the
process-wide memory write lock, in the design's order: reconcile
pending history against the file, apply the ops purely, back up when
due, insert the history rows pending, scrub the backups a forget must
leave, replace the file atomically, commit the rows, snapshot. A crash
between pending and replace, or between replace and commit, is settled
by the next reconcile from the file hashes the pending rows carry.

When a backup is due, see ``backups``. A forget scrubs every version of
its key out of every backup before the replace; a text another live
entry still holds goes by key alone.

A quote's evidence is the time of the owner message carrying it, never
the chat's latest message: an old quote lifts no tombstone, and neither
does a later quote that does not spell out the re-added text. A lift is
recorded in the same batch as an ``undo`` tombstone row, so the key can
be updated, moved and forgotten again afterwards without a quote.

After the replace, a busy database does not fail the write: the file has
landed, so the batch stays pending for reconcile (a failed tool result would
invite a duplicate retry).
"""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from maxd.memory.backups import back_up, scrub_backups
from maxd.memory.entries import Actor, Applied, Dropped, Op, OwnerMessage, Row, key_hash, parse
from maxd.memory.entry_ops import apply_ops
from maxd.memory.evidence import lift_time, quote_time
from maxd.memory.files import (
    MemoryChangedError,
    MemoryFile,
    MemoryFiles,
    MemorySnapshot,
    normalize_trailing_newline,
)
from maxd.store.memory_history import ChangeRow, MemoryHistoryStore, Tombstone, text_hash

_LOG = logging.getLogger(__name__)
type Keep = Callable[[bytes], None]

#: Pre-land seam (2b, msg 5603): under lock, pre-backup; False refuses.
type BeforeLand = Callable[[Applied, tuple[Op, ...]], bool]


def _now() -> datetime:
    return datetime.now(UTC).astimezone()


def _no_crash(point: str) -> None:
    """Production crash seam: nothing is injected between the steps."""


@dataclass(frozen=True, slots=True)
class WriteOutcome:
    """What one write did: the applied rows, refusals and the file after."""

    applied: Applied
    snapshot: MemorySnapshot

    @property
    def refused(self) -> bool:
        return bool(self.applied.dropped) and not self.applied.rows


class MemoryWriter:
    """Applies ops and owner saves to the memory files, with history."""

    def __init__(
        self,
        files: MemoryFiles,
        store: MemoryHistoryStore,
        backups: Path,
        now: Callable[[], datetime],
        crash: Callable[[str], None],
    ) -> None:
        self._files = files
        self._store = store
        self._backups = backups
        self._now = now
        self._on_committed: Callable[[MemorySnapshot], None] | None = None
        #: Test seam: called at "pending" and "replace" so a test can
        #: inject a crash between the steps. Production passes _no_crash.
        self._crash = crash

    def recent_changes(
        self, limit: int, before_id: int | None
    ) -> tuple[tuple[ChangeRow, ...], int | None]:
        """One page of committed MEMORY.md changes, newest first."""
        return self._store.recent_changes(limit, before_id)

    @classmethod
    def production(
        cls, files: MemoryFiles, store: MemoryHistoryStore, backups: Path
    ) -> "MemoryWriter":
        """The writer as the daemon runs it: real clock, no crash seam."""
        return cls(files, store, backups, _now, _no_crash)

    def on_committed_write(self, callback: Callable[[MemorySnapshot], None]) -> None:
        """Register the one committed-write listener (546 slice 3, dormant
        until wired): fired after the write lock is released, with the
        post-write MEMORY.md snapshot, for every committed memory write
        except the review's own — chat, reflection and owner saves all
        reach it through this one hook. A callback failure is logged and
        never fails the write that already committed."""
        self._on_committed = callback

    def _notify_committed(self, snapshot: MemorySnapshot) -> None:
        callback = self._on_committed
        if callback is None:
            return
        try:
            callback(snapshot)
        except Exception as error:
            _LOG.warning(
                "memory_committed_write_callback_failed",
                extra={"error": type(error).__name__},
            )

    def reconcile(self) -> None:
        """Settle pending history against the files; startup and pre-write."""
        with self._files.locked():
            self._reconcile_locked()

    def _reconcile_locked(self) -> None:
        memory = self._files.snapshot("memory")
        on_disk = {file: self._files.snapshot(file).sha256 for file in ("identity", "soul")}
        dropped = self._store.reconcile({**on_disk, "memory": memory.sha256}, self._now())
        if not dropped:
            return
        # The file matched neither hash, so it won and these ops were
        # dropped. One warning names each op's kind and key, never its
        # text; the store keeps only key hashes, so a key the file no
        # longer carries is named by its hash.
        names = {key_hash(name): name for name in ("identity", "soul", "memory")}
        try:
            for entry in parse(memory.data.decode("utf-8")).entries:
                names[key_hash(entry.key)] = entry.key
        except UnicodeDecodeError:
            pass
        _LOG.warning(
            "memory_pending_dropped",
            extra={
                "dropped_ops": [
                    {"kind": op.kind, "key": names.get(op.key_hash, op.key_hash)} for op in dropped
                ]
            },
        )

    def apply(
        self,
        ops: tuple[Op, ...],
        *,
        actor: Actor,
        owner_messages: tuple[OwnerMessage, ...],
        copy_keys: frozenset[str] | None,
        read_at: int | None = None,
        before_land: BeforeLand | None = None,
    ) -> WriteOutcome:
        """Apply ``ops`` in write order. ``before_land`` (None: unchanged
        callers) sees the result under the lock when rows would land;
        False lands nothing, no history, refuses ``fact_accounting``."""
        outcome = self._apply_locked(ops, actor, owner_messages, copy_keys, read_at, before_land)
        if outcome.applied.rows and actor != "review":
            # The review's own write must not re-trigger itself; its
            # finish re-evaluates once instead (546 design).
            self._notify_committed(outcome.snapshot)
        return outcome

    def _apply_locked(
        self,
        ops: tuple[Op, ...],
        actor: Actor,
        owner_messages: tuple[OwnerMessage, ...],
        copy_keys: frozenset[str] | None,
        read_at: int | None,
        before_land: BeforeLand | None,
    ) -> WriteOutcome:
        with self._files.locked(read_at):
            self._reconcile_locked()
            before = self._files.snapshot("memory")
            text = before.data.decode("utf-8")
            forgotten = self.forgotten_text_ops(ops, owner_messages)
            if forgotten and actor == "chat":
                dropped = (Dropped(forgotten[0], "forgotten"),)
                return WriteOutcome(Applied(text, (), dropped, text), before)
            kept = tuple(op for index, op in enumerate(ops) if index not in forgotten)
            applied = apply_ops(
                text,
                kept,
                self._store.key_state(),
                self._now().date(),
                actor=actor,
                owner_messages=owner_messages,
                copy_keys=copy_keys,
            )
            if forgotten:
                applied = self._remap(applied, ops, kept, forgotten)
            if not applied.rows:
                return WriteOutcome(applied, before)
            if before_land is not None and not before_land(applied, ops):
                refused = Applied(
                    text, (), (*applied.dropped, Dropped(None, "fact_accounting")), text
                )
                return WriteOutcome(refused, before)
            snapshot = self._land(ops, applied, before, actor, owner_messages)
            return WriteOutcome(applied, snapshot)

    def _land(
        self,
        ops: tuple[Op, ...],
        applied: Applied,
        before: MemorySnapshot,
        actor: Actor,
        owner_messages: tuple[OwnerMessage, ...],
    ) -> MemorySnapshot:
        """Back up when due, insert pending, scrub, replace, commit."""
        text = before.data.decode("utf-8")
        now = self._now()
        if actor == "review" or self._normalizes(text, applied.rows):
            back_up(self._backups, "memory", before.data, now)
        after_text = normalize_trailing_newline(applied.text)
        live = frozenset(text_hash(entry.text) for entry in parse(after_text).entries)
        batch = uuid4().hex
        self._store.insert_pending(
            batch,
            actor,
            applied.rows,
            {
                row.index: quote_time(ops[row.index].quote, owner_messages)
                or ops[row.index].evidence_at
                for row in applied.rows
            },
            self._lifts(ops, applied.rows, owner_messages),
            before.sha256,
            sha256(after_text.encode("utf-8")).hexdigest(),
            now,
            live,
        )
        self._inject("pending")
        # Before the replace, so a scrub failure fails the write
        # before anything landed; scrubbing only removes data, so a
        # crash after it loses no live entry.
        forgets = [row for row in applied.rows if row.op == "remove" and row.reason == "forget"]
        if forgets:
            # Every version history holds for the key, not just the
            # current line: a backup may keep an older one. A text
            # another live entry still holds goes by key alone, so that
            # entry's backup lines stay (task 543 review, round 3).
            texts = {row.before for row in forgets if row.before}
            texts.update(text for row in forgets for text in self._store.key_texts(row.key))
            kept = tuple(sorted(text for text in texts if text_hash(text) not in live))
            scrub_backups(self._backups, kept, frozenset(row.key for row in forgets))
        snapshot = self._files.replace_locked(
            "memory", after_text, lambda: self._still("memory", before)
        )
        self._inject("replace")
        self._commit(batch, now)
        return snapshot

    def forgotten_text_ops(
        self, ops: tuple[Op, ...], owner_messages: tuple[OwnerMessage, ...]
    ) -> tuple[int, ...]:
        """Ops re-adding a forgotten text under any key on older
        evidence. Only a quote sent after the forget and carrying the
        text lifts it. The chat tool runs this in its dry run too."""
        tombstones = self._store.tombstones()
        if not tombstones:
            return ()
        found: list[int] = []
        for index, op in enumerate(ops):
            if op.kind not in ("add", "update", "merge") or not op.text:
                continue
            for stone in tombstones:
                if stone.text_hash != text_hash(op.text):
                    continue
                sent = lift_time(op.quote, op.text, owner_messages)
                if sent is None or sent <= stone.forgotten_at:
                    found.append(index)
                    break
        return tuple(found)

    def _lifts(
        self,
        ops: tuple[Op, ...],
        rows: tuple[Row, ...],
        owner_messages: tuple[OwnerMessage, ...],
    ) -> tuple[tuple[str, str | None], ...]:
        """The tombstones the applied ops lift, to record as undo rows:
        a quote sent after the forget, carrying the new text, for the
        key or the text. The text hash rides only when the text was re-stated."""
        lifts: list[tuple[str, str | None]] = []
        for row in rows:
            op = ops[row.index]
            if op.kind not in ("add", "update", "merge") or not op.text:
                continue
            sent = lift_time(op.quote, op.text, owner_messages)
            if sent is None:
                continue
            for stone in self._store.tombstones():
                if sent <= stone.forgotten_at:
                    continue
                same_text = stone.text_hash == text_hash(op.text)
                if same_text or stone.key_hash == key_hash(row.key):
                    lift = (stone.key_hash, stone.text_hash if same_text else None)
                    if lift not in lifts:
                        lifts.append(lift)
        return tuple(lifts)

    @staticmethod
    def _remap(
        applied: Applied, ops: tuple[Op, ...], kept: tuple[Op, ...], forgotten: tuple[int, ...]
    ) -> Applied:
        """Row and dropped indexes back to the caller's op numbering, with
        the forgotten-text ops dropped by name (background writers)."""
        original = [index for index in range(len(ops)) if index not in forgotten]
        if len(original) != len(kept):
            raise RuntimeError("kept ops do not match the forgotten-text split")
        rows = tuple(replace(row, index=original[row.index]) for row in applied.rows)
        dropped = tuple(
            replace(drop, index=original[drop.index]) if drop.index is not None else drop
            for drop in applied.dropped
        ) + tuple(Dropped(index, "forgotten") for index in forgotten)
        return replace(applied, rows=rows, dropped=dropped)

    @staticmethod
    def _normalizes(text: str, rows: tuple[Row, ...]) -> bool:
        """Whether an op rewrites a tail-less line, gaining it a tail."""
        derived = {entry.key for entry in parse(text).entries if entry.derived}
        return any(row.key in derived and row.op in ("update", "merge") for row in rows)

    def owner_save(
        self, file: MemoryFile, content: str, base_sha256: str, read_at: int | None = None
    ) -> MemorySnapshot:
        """The owner's editor save: backup, pending row without text, replace.
        Raises :class:`MemoryChangedError` when the file moved since the editor
        read it, or an erase ran since the save arrived (``read_at``)."""
        snapshot = self._owner_save_locked(file, content, base_sha256, read_at)
        if file == "memory":
            self._notify_committed(snapshot)
        return snapshot

    def _owner_save_locked(
        self, file: MemoryFile, content: str, base_sha256: str, read_at: int | None
    ) -> MemorySnapshot:
        with self._files.locked(read_at, file):
            self._reconcile_locked()
            before = self._files.snapshot(file)
            if before.sha256 != base_sha256:
                raise MemoryChangedError(before.sha256)
            now = self._now()
            back_up(self._backups, file, before.data, now)
            after_text = normalize_trailing_newline(content)
            batch = uuid4().hex
            self._store.insert_textless_pending(
                batch,
                "owner",
                "owner_save",
                file,
                before.sha256,
                sha256(after_text.encode("utf-8")).hexdigest(),
                now,
            )
            self._inject("pending")
            _ = self._files.replace_locked(file, after_text, lambda: self._still(file, before))
            self._inject("replace")
            self._commit(batch, now)
            return self._files.snapshot(file)

    def tidy_rewrite(self, content: str, base_sha256: str) -> str | None:
        """The tidy rewrite through the one write path: reconcile first
        (a deferred forget settles instead of dropping), compare-and-
        swap, tombstone check, text-less history row, replace, commit.
        Returns a refusal, or None when written."""
        with self._files.locked():
            self._reconcile_locked()
            before = self._files.snapshot("memory")
            if before.sha256 != base_sha256:
                raise MemoryChangedError(before.sha256)
            if self._readds_forgotten(content, before.data.decode("utf-8")):
                return "The rewrite brings back a forgotten entry. No memory was overwritten."
            now = self._now()
            after_text = normalize_trailing_newline(content)
            batch = uuid4().hex
            self._store.insert_textless_pending(
                batch,
                "review",
                "tidy",
                "memory",
                before.sha256,
                sha256(after_text.encode("utf-8")).hexdigest(),
                now,
            )
            self._inject("pending")
            _ = self._files.replace_locked(
                "memory", after_text, lambda: self._still("memory", before)
            )
            self._inject("replace")
            self._commit(batch, now)
            return None

    def _readds_forgotten(self, content: str, current: str) -> bool:
        """Whether ``content`` carries a forgotten text ``current`` does not.

        A lifted re-add already in the file may stay; a forgotten text
        that is not in the file now may not return through a rewrite.
        """
        stones: tuple[Tombstone, ...] = self._store.tombstones()
        if not stones:
            return False
        present = {text_hash(entry.text) for entry in parse(current).entries}
        # Entry texts, plus any bare line spelling the forgotten text
        # as prose: a rewrite may not smuggle it back either way.
        carried = {text_hash(entry.text) for entry in parse(content).entries}
        carried.update(text_hash(line.strip().removeprefix("- ")) for line in content.splitlines())
        return any(
            stone.text_hash not in present and stone.text_hash in carried for stone in stones
        )

    def standing_write(
        self, file: MemoryFile, text: str, base: str, keep: Keep, read_at: int | None = None
    ) -> MemorySnapshot:
        """A gated IDENTITY.md or SOUL.md write, backed up through ``keep`` before replace.
        ``read_at`` refuses a write read before an erase (recheck-386-r2)."""
        with self._files.locked(read_at, file):
            self._reconcile_locked()
            before = self._files.snapshot(file)
            if before.sha256 != base:
                raise MemoryChangedError(before.sha256)
            keep(before.data)
            return self._files.replace_locked(file, text, lambda: self._still(file, before))

    def _still(self, file: MemoryFile, before: MemorySnapshot) -> None:
        """The file still holds ``before``; an outside edit is never replaced."""
        current = self._files.snapshot(file)
        if current.sha256 != before.sha256:
            raise MemoryChangedError(current.sha256)

    def _commit(self, batch: str, now: datetime) -> None:
        """Commit after the replace; a busy store leaves it to reconcile."""
        try:
            self._store.commit_batch(batch, now)
        except sqlite3.OperationalError as error:
            _LOG.warning(
                "memory_history_commit_deferred",
                extra={"batch_id": batch, "error": type(error).__name__},
            )

    def _inject(self, point: str) -> None:
        self._crash(point)
