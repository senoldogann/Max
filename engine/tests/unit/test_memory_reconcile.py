"""Pending-batch settlement in memory_reconcile (task 949)."""

from datetime import UTC, datetime
from pathlib import Path

from maxd.memory.entries import Row, key_hash
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_reconcile import DroppedPending, settled_batches

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def test_settled_batches_follows_matching_hash_prefix() -> None:
    empty: list[tuple[str, str, str]] = []
    chain = [("b1", "h0", "h1"), ("b2", "h1", "h2")]
    assert settled_batches(empty, "h0") == []
    assert settled_batches(chain, "h0") == []
    assert settled_batches(chain, "h1") == ["b1"]
    assert settled_batches(chain, "h2") == ["b1", "b2"]
    assert settled_batches(chain, "outside") == []
    assert settled_batches([("b1", "h0", "h1"), ("b2", "gap", "h2")], "h2") == []


def test_reconcile_reports_outside_edit_as_dropped_pending(tmp_path: Path) -> None:
    store = MemoryHistoryStore(tmp_path / "maxd.sqlite3")
    row = Row(0, "update", "home-city", "About you", None, "Old.", "New.", "said", None)
    store.insert_pending("b1", "chat", (row,), {0: NOW}, (), "h0", "h1", NOW)
    dropped = store.reconcile({"memory": "outside", "identity": "i0", "soul": "s0"}, NOW)
    assert dropped == (DroppedPending("update", key_hash("home-city")),)
    assert store.recent_changes(10, None) == ((), None)
