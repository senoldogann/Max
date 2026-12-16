"""Shadow reflection foundation (task 544): mode, proposed rows, capture."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.memory.entries import key_hash
from maxd.settings import Settings
from maxd.store.db import initialize_database
from maxd.store.memory_blanking import ForgetMark, blank_forgotten
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_proposed import MemoryProposedStore, ProposedRow

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ROW = ProposedRow(
    op="add",
    key="home-city",
    section="About you",
    section_before=None,
    before=None,
    after="Lives in Helsinki.",
    source="said",
    quote="I live in Helsinki",
    why="Owner named the home city.",
    evidence_at=NOW,
)


def _store(tmp_path: Path) -> MemoryProposedStore:
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('chat-1', 'Chat', ?)",
            (NOW.isoformat(),),
        )
    return MemoryProposedStore(path)


def test_mode_defaults_to_shadow_and_only_exact_on_writes() -> None:
    assert Settings.from_env({}).memory_reflection_mode == "shadow"
    assert Settings.from_env({"MAX_MEMORY_REFLECTION_MODE": "on"}).memory_reflection_mode == "on"
    for bad in ("ON", "off", "yes", "shadowy"):
        env = {"MAX_MEMORY_REFLECTION_MODE": bad}
        assert Settings.from_env(env).memory_reflection_mode == "shadow", bad


def test_record_shadow_and_capture_counts_include_empty_passes(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.record_shadow("chat-1", "batch-1", (ROW,), 3, "0" * 64, NOW)
    store.record_shadow("chat-1", "batch-2", (), 0, "0" * 64, NOW)
    counts = store.capture_counts("chat-1")
    assert (counts.passes, counts.proposed, counts.accepted) == (2, 3, 1)
    assert counts.capture_rate == pytest.approx(0.5)
    assert counts.checker_acceptance_rate == pytest.approx(1 / 3)
    assert store.capture_counts("other").capture_rate is None
    with pytest.raises(ValueError, match="proposed_count"):
        store.record_shadow("chat-1", "batch-3", (ROW,), 0, "0" * 64, NOW)
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        row = connection.execute(
            "SELECT state, actor, entry_key, why, quote, conversation_id,"
            " file_before_sha256, file_after_sha256, committed_at FROM memory_changes"
        ).fetchone()
    assert row == (
        "proposed",
        "reflection",
        "home-city",
        ROW.why,
        ROW.quote,
        "chat-1",
        "0" * 64,
        "0" * 64,
        None,
    )
    # Proposed evidence never makes a later real op stale or forgotten.
    assert MemoryHistoryStore(tmp_path / "maxd.sqlite3").key_state() == {}


def test_a_forget_blanks_proposed_text_key_why_and_quote(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.record_shadow("chat-1", "batch-1", (ROW,), 1, "0" * 64, NOW)
    mark = ForgetMark(key_hash("home-city"), None, NOW.isoformat())
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        assert blank_forgotten(connection, (mark,))
        row = connection.execute(
            "SELECT before_text, after_text, entry_key, why, quote FROM memory_changes"
        ).fetchone()
    assert row == (None, None, None, None, None)
