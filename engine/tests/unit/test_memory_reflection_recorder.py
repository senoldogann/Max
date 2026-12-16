"""Shadow recorder: checked ops become proposed rows (task 544)."""

import hashlib
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from maxd.memory.entries import Op
from maxd.memory.reflection_ops import AcceptedOp, CheckedOps, ReflectionOp, check_ops
from maxd.memory.reflection_recorder import record_shadow_pass
from maxd.store.db import initialize_database
from maxd.store.memory_proposed import MemoryProposedStore

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
FILE = """# Memory

## Preferences
- Prices in euros. _said · 2026-12-01 · prices-euros_
"""


def _store(tmp_path: Path) -> MemoryProposedStore:
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('chat-1', 'Chat', ?)",
            (NOW.isoformat(),),
        )
    return MemoryProposedStore(path)


def _rows(tmp_path: Path) -> list[tuple[object, ...]]:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        return connection.execute(
            "SELECT state, op, entry_key, section, section_before, before_text,"
            " after_text, source, quote, why, evidence_at,"
            " file_before_sha256, file_after_sha256"
            " FROM memory_changes ORDER BY id"
        ).fetchall()


def test_add_and_update_record_proposed_rows_and_leave_the_file_alone(
    tmp_path: Path,
) -> None:
    memory_file = tmp_path / "MEMORY.md"
    memory_file.write_text(FILE, encoding="utf-8")
    owner_messages = (
        ("Max is my main project now, honestly.", NOW - timedelta(hours=2)),
        ("Please always show prices in euros.", NOW - timedelta(hours=1)),
    )
    checked = check_ops(
        (
            ReflectionOp(
                kind="add",
                section="Projects",
                key="project-max",
                text="Max is the main project.",
                quote="Max is my main project now",
                why="Owner said Max is the main project.",
            ),
            ReflectionOp(
                kind="update",
                section=None,
                key="prices-euros",
                text="Prices in euros, always.",
                quote="always show prices in euros",
                why="Owner repeated the currency preference.",
            ),
            ReflectionOp(
                kind="add",
                section="Projects",
                key="project-other",
                text="Another project.",
                quote="never said this",
                why="Owner mentioned another project.",
            ),
        ),
        file_text=FILE,
        key_state={},
        today=date(2026, 12, 16),
        owner_messages=owner_messages,
        copy_keys=None,
    )
    assert len(checked.accepted) == 2
    assert len(checked.dropped) == 1

    store = _store(tmp_path)
    record_shadow_pass(
        store,
        "chat-1",
        "batch-1",
        checked,
        proposed_count=3,
        file_text=FILE,
        now=NOW,
    )

    digest = hashlib.sha256(FILE.encode("utf-8")).hexdigest()
    assert _rows(tmp_path) == [
        (
            "proposed",
            "add",
            "project-max",
            "Projects",
            None,
            None,
            "Max is the main project.",
            "said",
            "Max is my main project now",
            "Owner said Max is the main project.",
            (NOW - timedelta(hours=2)).isoformat(),
            digest,
            digest,
        ),
        (
            "proposed",
            "update",
            "prices-euros",
            "Preferences",
            "Preferences",
            "Prices in euros.",
            "Prices in euros, always.",
            "said",
            "always show prices in euros",
            "Owner repeated the currency preference.",
            (NOW - timedelta(hours=1)).isoformat(),
            digest,
            digest,
        ),
    ]
    counts = store.capture_counts("chat-1")
    assert (counts.passes, counts.proposed, counts.accepted) == (1, 3, 2)
    assert memory_file.read_text(encoding="utf-8") == FILE


def test_an_empty_pass_still_records_its_capture_row(tmp_path: Path) -> None:
    store = _store(tmp_path)
    record_shadow_pass(
        store,
        "chat-1",
        "batch-1",
        CheckedOps((), ()),
        proposed_count=2,
        file_text=FILE,
        now=NOW,
    )
    counts = store.capture_counts("chat-1")
    assert (counts.passes, counts.proposed, counts.accepted) == (1, 2, 0)
    assert _rows(tmp_path) == []


def test_an_unrecordable_op_raises_and_records_nothing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bad_ops = (
        Op(kind="remove", key="prices-euros"),
        Op(kind="add", key="project-max", text="Max is the main project."),
        Op(kind="add", section="Projects", text="Max is the main project."),
        Op(kind="add", section="Projects", key="project-max"),
        Op(kind="update", key="no-such-key", text="Prices in dollars."),
    )
    for index, op in enumerate(bad_ops):
        checked = CheckedOps((AcceptedOp(op, "A why."),), ())
        with pytest.raises(ValueError):
            record_shadow_pass(
                store,
                "chat-1",
                f"batch-{index}",
                checked,
                proposed_count=1,
                file_text=FILE,
                now=NOW,
            )
    counts = store.capture_counts("chat-1")
    assert (counts.passes, counts.proposed, counts.accepted) == (0, 0, 0)
    assert _rows(tmp_path) == []


def test_proposed_count_below_accepted_is_refused_by_the_store(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    op = Op(
        kind="add",
        section="Projects",
        key="project-max",
        text="Max is the main project.",
        source="said",
        quote="Max is my main project now",
        evidence_at=NOW,
    )
    checked = CheckedOps((AcceptedOp(op, "Owner said so."),), ())
    with pytest.raises(ValueError, match="proposed_count"):
        record_shadow_pass(
            store,
            "chat-1",
            "batch-1",
            checked,
            proposed_count=0,
            file_text=FILE,
            now=NOW,
        )
    assert store.capture_counts("chat-1").passes == 0
    assert _rows(tmp_path) == []
