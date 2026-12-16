"""The undo journal's limits and its damaged and orphaned copies (task 322 review, L5)."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.files import journal as journal_module
from maxd.files.journal import (
    MAX_ENTRIES,
    MAX_TOTAL_BYTES,
    ORPHAN_AFTER,
    JournalDamaged,
    JournalEntry,
    UndoJournal,
    digest,
    expired,
    orphans,
)

_NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def _entry(name: str, age: timedelta, size: int) -> JournalEntry:
    return JournalEntry(name, "/a", _NOW - age, size, digest(b""), False)


def test_past_the_byte_cap_the_oldest_go() -> None:
    third = MAX_TOTAL_BYTES // 3
    entries = [_entry(str(index), timedelta(minutes=index), third) for index in range(4)]
    assert {entry.entry_id for entry in expired(entries, _NOW, None)} == {"3"}
    # A copy about to be kept counts too.
    assert {entry.entry_id for entry in expired(entries, _NOW, third)} == {"2", "3"}


def test_a_copy_about_to_be_kept_counts_against_the_entry_cap() -> None:
    entries = [_entry(str(index), timedelta(seconds=index), 0) for index in range(MAX_ENTRIES)]
    assert expired(entries, _NOW, None) == ()
    # Even an empty previous file is one more copy.
    assert [entry.entry_id for entry in expired(entries, _NOW, 0)] == [str(MAX_ENTRIES - 1)]


def test_an_orphan_bin_goes_only_once_it_is_old() -> None:
    bins = {"kept": _NOW, "young": _NOW - timedelta(minutes=1), "old": _NOW - ORPHAN_AFTER * 2}
    assert orphans(bins, frozenset({"kept"}), _NOW) == ("old",)


def _journal(tmp_path: Path) -> UndoJournal:
    return UndoJournal(tmp_path / "file-undo", lambda: _NOW)


def test_a_copy_writes_its_json_last_and_an_orphan_is_pruned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = _journal(tmp_path)
    folder = tmp_path / "file-undo"
    written: list[str] = []
    real_write = UndoJournal._write  # pyright: ignore[reportPrivateUsage] - recording the order

    def recording(self: UndoJournal, name: str, data: bytes) -> None:
        written.append(Path(name).suffix)
        real_write(self, name, data)

    monkeypatch.setattr(journal_module.UndoJournal, "_write", recording)
    journal.record(Path("/w/a.txt"), b"old", b"new", False)
    assert written == [".bin", ".json"]
    # A .bin whose .json never landed, older than the grace period, is pruned.
    orphan = folder / "stray.bin"
    orphan.write_bytes(b"left behind")
    stale = (_NOW - ORPHAN_AFTER * 2).timestamp()
    os.utime(orphan, (stale, stale))
    assert journal.newest(Path("/w/a.txt")) is not None
    assert not orphan.exists()


def test_a_copy_of_the_wrong_size_is_not_restored(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.record(Path("/w/a.txt"), b"original", b"new", False)
    entry = journal.newest(Path("/w/a.txt"))
    assert entry is not None
    (tmp_path / "file-undo" / f"{entry.entry_id}.bin").write_bytes(b"orig")
    with pytest.raises(JournalDamaged):
        journal.content(entry)


def test_the_journal_keeps_what_max_wrote(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    journal.record(Path("/w/a.txt"), b"before", b"after", True)
    entry = journal.newest(Path("/w/a.txt"))
    assert entry is not None
    assert entry.after_sha256 == digest(b"after") and entry.before_marked
    assert journal.content(entry) == b"before"
