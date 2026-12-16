"""IDENTITY.md through the one write path's history (task 540).

Found while merging main's task 543 writer into the IDENTITY.md branch:
reconcile sorted every owner save that was not SOUL.md's into the
MEMORY.md chain, so an IDENTITY.md save whose commit was deferred was
settled against MEMORY.md's hash, dropped, and logged as an outside edit.
"""

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.memory import MemoryFiles
from maxd.memory.writer import MemoryWriter
from maxd.store.memory_history import MemoryHistoryStore

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


class _Crash(Exception):
    pass


def _writer(tmp_path: Path, crash_at: str | None = None) -> tuple[MemoryFiles, MemoryWriter]:
    templates = tmp_path / "defaults"
    templates.mkdir(exist_ok=True)
    for name, text in (("IDENTITY.md", "- **Name:** Max\n"), ("SOUL.md", "soul\n")):
        (templates / name).write_text(text, encoding="utf-8")
    (templates / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    files.ensure_seeded()

    def crash(point: str) -> None:
        if point == crash_at:
            raise _Crash

    store = MemoryHistoryStore(tmp_path / "data" / "maxd.sqlite3")
    return files, MemoryWriter(files, store, tmp_path / "backups", now=lambda: NOW, crash=crash)


def _states(tmp_path: Path) -> list[str]:
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        rows = connection.execute("SELECT state FROM memory_changes ORDER BY id").fetchall()
    return [state for (state,) in rows]


def test_a_deferred_identity_save_commits_on_reconcile(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    files, writer = _writer(tmp_path, crash_at="replace")
    base = files.snapshot("identity").sha256
    with pytest.raises(_Crash):
        _ = writer.owner_save("identity", "- **Name:** Pax\n", base)
    assert _states(tmp_path) == ["pending"]

    _, recovered = _writer(tmp_path)
    with caplog.at_level(logging.WARNING, logger="maxd.memory.writer"):
        recovered.reconcile()
    assert _states(tmp_path) == ["committed"]
    assert [r for r in caplog.records if r.message == "memory_pending_dropped"] == []
    assert files.read().identity == "- **Name:** Pax\n"
