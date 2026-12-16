"""Task 543: the memory write order against a real store and real files.

Crash injection between pending and replace, and between replace and
commit, reconciles from the hashes the pending rows carry, chain included.
A busy database after the replace does not fail the write.
"""

import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.memory import MemoryFiles
from maxd.memory.backups import back_up
from maxd.memory.entries import Op, line_hash
from maxd.memory.writer import MemoryWriter
from maxd.store.memory_history import MemoryHistoryStore

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
MEMORY = "# Memory\n\n## About you\n\n- Lives in Helsinki. _said · 2026-12-01 · home-city_\n"


class _Crash(Exception):
    pass


def _setup(
    tmp_path: Path, crash: Callable[[str], None] | None = None
) -> tuple[MemoryFiles, MemoryHistoryStore, MemoryWriter]:
    templates = tmp_path / "defaults"
    templates.mkdir(exist_ok=True)
    (templates / "IDENTITY.md").write_text("- **Name:** Max\n", encoding="utf-8")
    (templates / "SOUL.md").write_text("soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    files.ensure_seeded()
    store = MemoryHistoryStore(tmp_path / "data" / "maxd.sqlite3")
    writer = MemoryWriter(
        files,
        store,
        tmp_path / "backups",
        now=lambda: NOW,
        crash=crash if crash is not None else lambda point: None,
    )
    return files, store, writer


def _update(text: str = "Lives in Espoo.", evidence: datetime = NOW) -> Op:
    return Op(
        kind="update",
        key="home-city",
        text=text,
        source="said",
        bases=(("home-city", line_hash("Lives in Helsinki.")),),
        evidence_at=evidence,
    )


def _rows(tmp_path: Path) -> list[tuple[str, str, str | None, str | None]]:
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        return connection.execute(
            "SELECT state, op, before_text, after_text FROM memory_changes ORDER BY id"
        ).fetchall()


def test_crash_between_pending_and_replace_reconciles_to_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def crash(point: str) -> None:
        if point == "pending":
            raise _Crash

    files, _, writer = _setup(tmp_path, crash)
    with pytest.raises(_Crash):
        _ = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    assert "Helsinki" in files.read().memory
    assert [row[0] for row in _rows(tmp_path)] == ["pending"]

    _, _, recovered = _setup(tmp_path)
    with caplog.at_level(logging.WARNING, logger="maxd.memory.writer"):
        recovered.reconcile()
    assert _rows(tmp_path) == []
    assert "Helsinki" in files.read().memory
    # The file still carries the chain's before-hash: an ordinary crash
    # drop, not an outside edit, so no dropped-pending warning.
    assert [r for r in caplog.records if r.message == "memory_pending_dropped"] == []


def test_crash_between_replace_and_commit_reconciles_to_committed(tmp_path: Path) -> None:
    def crash(point: str) -> None:
        if point == "replace":
            raise _Crash

    files, _, writer = _setup(tmp_path, crash)
    with pytest.raises(_Crash):
        _ = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    assert "Espoo" in files.read().memory
    assert [row[0] for row in _rows(tmp_path)] == ["pending"]

    _, _, recovered = _setup(tmp_path)
    recovered.reconcile()
    assert _rows(tmp_path) == [("committed", "update", "Lives in Helsinki.", "Lives in Espoo.")]


def _busy_commit(store: MemoryHistoryStore, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(batch_id: str, now: datetime) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "commit_batch", locked)


def test_chain_of_pending_batches_reconciles_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files, store, writer = _setup(tmp_path)
    _busy_commit(store, monkeypatch)
    first = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    assert first.applied.rows  # busy after replace: the write still lands
    second_op = Op(
        kind="update",
        key="home-city",
        text="Lives in Vantaa.",
        source="said",
        bases=(("home-city", line_hash("Lives in Espoo.")),),
        evidence_at=NOW,
    )
    # The second write reconciles the first pending batch, then its own
    # commit is busy too; force a chain by re-pending the first batch.
    second = writer.apply((second_op,), actor="chat", owner_messages=(), copy_keys=None)
    assert second.applied.rows
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        _ = connection.execute("UPDATE memory_changes SET state = 'pending', committed_at = NULL")
    assert [row[0] for row in _rows(tmp_path)] == ["pending", "pending"]
    assert "Vantaa" in files.read().memory

    _, _, recovered = _setup(tmp_path)
    recovered.reconcile()
    assert [row[0] for row in _rows(tmp_path)] == ["committed", "committed"]


def test_chain_reconcile_commits_only_what_the_file_proves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files, store, writer = _setup(tmp_path)
    _busy_commit(store, monkeypatch)
    _ = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    second_op = Op(
        kind="update",
        key="home-city",
        text="Lives in Vantaa.",
        source="said",
        bases=(("home-city", line_hash("Lives in Espoo.")),),
        evidence_at=NOW,
    )
    _ = writer.apply((second_op,), actor="chat", owner_messages=(), copy_keys=None)
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        _ = connection.execute("UPDATE memory_changes SET state = 'pending', committed_at = NULL")
    # The file is back at the first batch's result: only it landed.
    memory_path = tmp_path / "data" / "MEMORY.md"
    _ = memory_path.write_text(
        MEMORY.replace("Helsinki", "Espoo").replace("2026-12-01", "2026-12-14"),
        encoding="utf-8",
    )
    _, _, recovered = _setup(tmp_path)
    recovered.reconcile()
    assert [(row[0], row[3]) for row in _rows(tmp_path)] == [("committed", "Lives in Espoo.")]
    assert "Espoo" in files.read().memory


def test_busy_database_after_replace_does_not_fail_the_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files, store, writer = _setup(tmp_path)
    real_commit = store.commit_batch

    def commit_under_lock(batch_id: str, now: datetime) -> None:
        # A real exclusive lock, met only at commit time (after replace).
        holder = sqlite3.connect(tmp_path / "data" / "maxd.sqlite3")
        try:
            _ = holder.execute("BEGIN EXCLUSIVE")
            real_connect = getattr(store, "_connect")  # noqa: B009

            def short_timeout() -> sqlite3.Connection:
                connection = real_connect()
                _ = connection.execute("PRAGMA busy_timeout = 200")
                return connection

            monkeypatch.setattr(store, "_connect", short_timeout)
            try:
                real_commit(batch_id, now)
            finally:
                monkeypatch.setattr(store, "_connect", real_connect)
        finally:
            holder.rollback()
            holder.close()

    monkeypatch.setattr(store, "commit_batch", commit_under_lock)
    outcome = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    # The file landed and the result is success; the batch stays pending.
    assert outcome.applied.rows
    assert "Espoo" in files.read().memory
    assert [row[0] for row in _rows(tmp_path)] == ["pending"]
    # The next reconcile commits it; no duplicate retry was invited.
    writer.reconcile()
    assert [row[0] for row in _rows(tmp_path)] == ["committed"]


def test_owner_save_writes_a_textless_row_and_a_backup(tmp_path: Path) -> None:
    files, _, writer = _setup(tmp_path)
    saved = writer.owner_save(
        "memory", "# Memory\n\nOwner text.\n", files.snapshot("memory").sha256
    )
    assert saved.data == b"# Memory\n\nOwner text.\n"
    with sqlite3.connect(tmp_path / "data" / "maxd.sqlite3") as connection:
        rows = connection.execute(
            "SELECT actor, op, before_text, after_text, state FROM memory_changes"
        ).fetchall()
    assert rows == [("owner", "owner_save", None, None, "committed")]
    backups = list((tmp_path / "backups").glob("MEMORY-*.md"))
    assert len(backups) == 1
    assert "Helsinki" in backups[0].read_text(encoding="utf-8")


def test_forget_blanks_history_and_leaves_a_tombstone(tmp_path: Path) -> None:
    files, store, writer = _setup(tmp_path)
    _ = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    forget = Op(
        kind="remove",
        key="home-city",
        reason="forget",
        bases=(("home-city", line_hash("Lives in Espoo.")),),
        evidence_at=NOW,
    )
    outcome = writer.apply((forget,), actor="chat", owner_messages=(), copy_keys=None)
    assert outcome.applied.rows
    assert "home-city" not in files.read().memory
    assert all(row[2] is None and row[3] is None for row in _rows(tmp_path))
    stones = store.tombstones()
    assert len(stones) == 1 and stones[0].forgotten_at == NOW


def test_crash_then_outside_edit_dropped_forget_blanks_history_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Crash between pending and replace, file edited outside Max, then
    reconcile: the file wins and the pending forget drops, but the
    forgotten text must not stay readable in memory_changes, and the
    drop is logged once by kind and key, never by text."""
    files, _, writer = _setup(tmp_path)
    _ = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)

    def crash(point: str) -> None:
        if point == "pending":
            raise _Crash

    _, _, crashing = _setup(tmp_path, crash)
    forget = Op(
        kind="remove",
        key="home-city",
        reason="forget",
        bases=(("home-city", line_hash("Lives in Espoo.")),),
        evidence_at=NOW,
    )
    with pytest.raises(_Crash):
        _ = crashing.apply((forget,), actor="chat", owner_messages=(), copy_keys=None)
    assert [row[0] for row in _rows(tmp_path)] == ["committed", "pending"]
    # Edited outside Max after the crash: neither pending hash matches.
    memory_path = tmp_path / "data" / "MEMORY.md"
    _ = memory_path.write_text(files.read().memory + "\nOwner note.\n", encoding="utf-8")

    _, _, recovered = _setup(tmp_path)
    with caplog.at_level(logging.WARNING, logger="maxd.memory.writer"):
        recovered.reconcile()
    # The file wins as edited, entry included; the pending row is gone.
    assert "Owner note." in files.read().memory
    assert "Lives in Espoo." in files.read().memory
    rows = _rows(tmp_path)
    assert [row[0] for row in rows] == ["committed"]
    assert all(row[2] is None and row[3] is None for row in rows)
    dropped = [r for r in caplog.records if r.message == "memory_pending_dropped"]
    assert len(dropped) == 1
    assert dropped[0].levelno == logging.WARNING
    assert dropped[0].__dict__["dropped_ops"] == [{"kind": "remove", "key": "home-city"}]
    assert "Espoo" not in str(dropped[0].__dict__)
    assert "Helsinki" not in str(dropped[0].__dict__)


def test_back_up_keeps_ten_latest_plus_seven_daily(tmp_path: Path) -> None:
    directory = tmp_path / "backups"
    # One copy a day for ten days, then ten more on the last day.
    for day in range(10):
        back_up(directory, "memory", f"day {day}".encode(), NOW - timedelta(days=9 - day))
    for i in range(10):
        back_up(directory, "memory", f"latest {i}".encode(), NOW + timedelta(minutes=i + 1))
    kept = sorted(path.read_text(encoding="utf-8") for path in directory.glob("MEMORY-*.md"))
    # Ten latest (the minute copies, also today's daily copy) plus the
    # newest of each of the six earlier days inside the seven-day window.
    assert kept == sorted(
        [f"latest {i}" for i in range(10)] + [f"day {day}" for day in range(3, 9)]
    )


def test_backup_due_only_for_review_and_normalizing_ops(tmp_path: Path) -> None:
    files, _, writer = _setup(tmp_path)
    # A plain chat update of a tailed line takes no backup.
    _ = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    assert list((tmp_path / "backups").glob("MEMORY-*.md")) == []
    # A review write backs up first.
    review = Op(
        kind="update",
        key="home-city",
        text="In Espoo.",
        source="said",
        bases=(("home-city", line_hash("Lives in Espoo.")),),
    )
    _ = writer.apply((review,), actor="review", owner_messages=(), copy_keys=None)
    assert len(list((tmp_path / "backups").glob("MEMORY-*.md"))) == 1
    assert "In Espoo." in files.read().memory


def test_normalizing_a_tail_less_line_backs_up(tmp_path: Path) -> None:
    memory = "# Memory\n\n## Preferences\n\n- Likes tea.\n"
    templates = tmp_path / "defaults"
    templates.mkdir(exist_ok=True)
    (templates / "IDENTITY.md").write_text("- **Name:** Max\n", encoding="utf-8")
    (templates / "SOUL.md").write_text("soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text(memory, encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    files.ensure_seeded()
    from maxd.memory.entries import derived_key

    key = derived_key("Likes tea.")
    writer = MemoryWriter(
        files,
        MemoryHistoryStore(tmp_path / "data" / "maxd.sqlite3"),
        tmp_path / "backups",
        now=lambda: NOW,
        crash=lambda point: None,
    )
    op = Op(
        kind="update",
        key=key,
        text="Likes black tea.",
        source="said",
        bases=((key, line_hash("Likes tea.")),),
        evidence_at=NOW,
    )
    outcome = writer.apply((op,), actor="chat", owner_messages=(), copy_keys=None)
    assert outcome.applied.rows
    assert len(list((tmp_path / "backups").glob("MEMORY-*.md"))) == 1
    assert f"· {key}_" in files.read().memory


def test_before_land_refusal_lands_nothing_and_writes_no_history(tmp_path: Path) -> None:
    from maxd.memory.entries import Applied
    from maxd.memory.review_accounting import before_land_check

    files, _, writer = _setup(tmp_path)
    seen: list[tuple[int, str]] = []
    op = Op(
        kind="update",
        key="home-city",
        text="In Helsinki.",
        source="said",
        bases=(("home-city", line_hash("Lives in Helsinki.")),),
    )

    def refuse(applied: Applied, ops: tuple[Op, ...]) -> bool:
        seen.append((len(applied.rows), applied.before_text))
        return False

    outcome = writer.apply((op,), actor="review", owner_messages=(), copy_keys=None,
                           before_land=refuse)  # fmt: skip
    assert outcome.refused and outcome.applied.rows == () and seen == [(1, MEMORY)]
    assert [drop.reason for drop in outcome.applied.dropped] == ["fact_accounting"]
    assert outcome.applied.text == MEMORY and "Lives in Helsinki." in files.read().memory
    assert _rows(tmp_path) == [] and list((tmp_path / "backups").glob("MEMORY-*.md")) == []
    landed = writer.apply((op,), actor="review", owner_messages=(), copy_keys=None,
                          before_land=before_land_check)  # fmt: skip
    assert landed.applied.rows and "In Helsinki." in files.read().memory
    assert [row[0] for row in _rows(tmp_path)] == ["committed"]


def test_before_land_not_called_when_nothing_would_land(tmp_path: Path) -> None:
    _, _, writer = _setup(tmp_path)
    calls: list[int] = []
    op = Op(kind="update", key="home-city", text="Lives in Helsinki.", source="said",
            bases=(("home-city", line_hash("Lives in Helsinki.")),))  # fmt: skip
    outcome = writer.apply(
        (op,),
        actor="review",
        owner_messages=(),
        copy_keys=None,
        before_land=lambda applied, ops: calls.append(1) or True,
    )
    assert calls == [] and [drop.reason for drop in outcome.applied.dropped] == ["unchanged"]


def test_committed_write_callback_fires_for_chat_and_owner_memory_save(
    tmp_path: Path,
) -> None:
    files, _, writer = _setup(tmp_path)
    seen: list[bytes] = []
    writer.on_committed_write(lambda snapshot: seen.append(snapshot.data))
    outcome = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    assert outcome.applied.rows and seen == [outcome.snapshot.data]
    base = files.snapshot("memory").sha256
    saved = writer.owner_save("memory", MEMORY.replace("Helsinki", "Tampere"), base)
    assert seen[-1] == saved.data and len(seen) == 2


def test_committed_write_callback_skips_review_soul_and_no_rows(tmp_path: Path) -> None:
    files, _, writer = _setup(tmp_path)
    seen: list[bytes] = []
    writer.on_committed_write(lambda snapshot: seen.append(snapshot.data))
    # The review's own write must not re-trigger itself.
    landed = writer.apply((_update(),), actor="review", owner_messages=(), copy_keys=None)
    assert landed.applied.rows and seen == []
    # A SOUL.md owner save is not a memory write.
    writer.owner_save("soul", "new soul\n", files.snapshot("soul").sha256)
    assert seen == []
    # Nothing landed, nothing fires.
    unchanged = Op(kind="update", key="home-city", text="Lives in Espoo.", source="said",
                   bases=((("home-city"), line_hash("Lives in Espoo.")),))  # fmt: skip
    outcome = writer.apply((unchanged,), actor="chat", owner_messages=(), copy_keys=None)
    assert not outcome.applied.rows and seen == []


def test_committed_write_callback_failure_never_fails_the_write(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from maxd.memory.files import MemorySnapshot

    files, _, writer = _setup(tmp_path)

    def boom(snapshot: MemorySnapshot) -> None:
        raise RuntimeError("listener broke")

    writer.on_committed_write(boom)
    with caplog.at_level(logging.WARNING):
        outcome = writer.apply((_update(),), actor="chat", owner_messages=(), copy_keys=None)
    assert outcome.applied.rows and "Lives in Espoo." in files.read().memory
    assert "memory_committed_write_callback_failed" in caplog.text
