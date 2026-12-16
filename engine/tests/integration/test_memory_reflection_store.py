"""Reflection store queries (task 544 slice 4 step 1): pair comparisons,
daily cap, watermark and failure writes."""

import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from maxd.memory.reflection_trigger import MAX_PASSES_PER_DAY, decide
from maxd.store.db import initialize_database
from maxd.store.memory_reflection import OWNER_MESSAGE_LIMIT, MemoryReflectionStore

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
DAY = date(2026, 12, 15)
QUIET_AGO = NOW - timedelta(minutes=31)


def _store(tmp_path: Path) -> MemoryReflectionStore:
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    return MemoryReflectionStore(path)


def _chat(
    tmp_path: Path,
    chat: str,
    *,
    kind: str = "chat",
    watermark: datetime | None = None,
    watermark_id: str | None = None,
) -> None:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at, kind, memory_reflected_at,"
            " memory_reflected_message_id) VALUES (?, 'Chat', ?, ?, ?, ?)",
            (
                chat,
                (NOW - timedelta(days=2)).isoformat(),
                kind,
                watermark.isoformat() if watermark else None,
                watermark_id,
            ),
        )


def _message(
    tmp_path: Path,
    chat: str,
    message_id: str,
    at: datetime,
    *,
    role: str = "user",
    kind: str | None = None,
    text: str = "I moved to Espoo.",
) -> None:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, kind)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (message_id, chat, role, text, at.isoformat(), kind),
        )


def test_candidates_are_quiet_new_owner_chats_oldest_quiet_first(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _chat(tmp_path, "older")
    _message(tmp_path, "older", "m1", NOW - timedelta(hours=3))
    _chat(tmp_path, "newer", kind="schedule")
    _message(tmp_path, "newer", "m2", QUIET_AGO)
    _message(tmp_path, "newer", "m3", QUIET_AGO, role="assistant", text="Noted.")
    _chat(tmp_path, "engine", kind="engine")
    _message(tmp_path, "engine", "m4", QUIET_AGO)
    _chat(tmp_path, "busy")
    _message(tmp_path, "busy", "m5", NOW - timedelta(minutes=29))
    _chat(tmp_path, "seen", watermark=QUIET_AGO, watermark_id="m6")
    _message(tmp_path, "seen", "m6", QUIET_AGO)
    _chat(tmp_path, "prompt-only", kind="schedule")
    _message(tmp_path, "prompt-only", "m7", QUIET_AGO, kind="scheduled_event")

    candidates = store.candidates(NOW, DAY)

    assert [c.conversation_id for c in candidates] == ["older", "newer"]
    older, newer = candidates
    # A NULL watermark falls back to the creation stamp, id coalesced.
    assert older.watermark == NOW - timedelta(days=2) and older.watermark_id == ""
    assert (newer.newest_owner_at, newer.newest_owner_id) == (QUIET_AGO, "m2")
    assert newer.last_message_at == QUIET_AGO and newer.passes_today == 0
    state = newer.trigger_state(
        memory_effective="allow", in_flight=False, shutting_down=False, day_ends_at=NOW
    )
    assert decide(state, NOW).action == "run"


def test_candidate_same_timestamp_pair_and_failure_row(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _chat(tmp_path, "deferred", watermark=QUIET_AGO, watermark_id="m-b")
    _message(tmp_path, "deferred", "m-a", QUIET_AGO)  # examined: sorts before
    _message(tmp_path, "deferred", "m-c", QUIET_AGO)  # deferred: sorts after
    _chat(tmp_path, "done", watermark=QUIET_AGO, watermark_id="m-c")
    _message(tmp_path, "done", "a-m", QUIET_AGO)
    assert store.record_failure("deferred", QUIET_AGO, "m-b", QUIET_AGO, "m-c", NOW) == 1
    # A failure row from a moved watermark must not count or advance.
    assert store.record_failure("done", QUIET_AGO - timedelta(hours=1), "", None, None, NOW) == 1

    (candidate,) = store.candidates(NOW, DAY)

    assert candidate.conversation_id == "deferred"
    assert candidate.newest_owner_id == "m-c" and candidate.failures == 1
    assert candidate.failure_examined_through == QUIET_AGO
    assert candidate.failure_examined_through_id == "m-c"


def test_owner_messages_after_pair_ordered_and_capped(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _chat(tmp_path, "chat")
    _message(tmp_path, "chat", "m-a", QUIET_AGO)
    _message(tmp_path, "chat", "m-b", QUIET_AGO)
    _message(tmp_path, "chat", "m-c", QUIET_AGO, role="assistant")
    _message(tmp_path, "chat", "m-d", QUIET_AGO, kind="scheduled_event")
    for index in range(OWNER_MESSAGE_LIMIT + 5):
        _message(tmp_path, "chat", f"bulk-{index:04d}", QUIET_AGO + timedelta(minutes=1))

    messages = store.owner_messages("chat", QUIET_AGO, "m-a")

    assert len(messages) == OWNER_MESSAGE_LIMIT
    assert messages[0].id == "m-b" and messages[1].id == "bulk-0000"
    assert all(m.role == "user" and m.kind is None for m in messages)


def test_claim_refund_and_daily_cap_survive_restart(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for _ in range(MAX_PASSES_PER_DAY):
        assert store.claim_pass(DAY, NOW)
    assert not store.claim_pass(DAY, NOW)
    assert store.passes_on(DAY) == MAX_PASSES_PER_DAY
    assert store.passes_on(DAY + timedelta(days=1)) == 0

    store.refund_pass(DAY, NOW)  # launcher refused: the pass comes back
    assert MemoryReflectionStore(tmp_path / "maxd.sqlite3").claim_pass(DAY, NOW)
    store.refund_pass(DAY + timedelta(days=1), NOW)  # no claim: mints nothing
    assert store.passes_on(DAY + timedelta(days=1)) == 0


def test_advance_watermark_clears_failure_and_never_regresses(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _chat(tmp_path, "chat", watermark=QUIET_AGO, watermark_id="m-a")
    _message(tmp_path, "chat", "m-b", QUIET_AGO)
    assert store.record_failure("chat", QUIET_AGO, "m-a", QUIET_AGO, "m-b", NOW) == 1

    store.advance_watermark("chat", QUIET_AGO, "m-b")
    store.advance_watermark("chat", QUIET_AGO, "m-a")  # stale: no regress

    assert store.candidates(NOW, DAY) == ()
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        row = connection.execute(
            "SELECT memory_reflected_message_id FROM conversations WHERE id = 'chat'"
        ).fetchone()
        failures = connection.execute("SELECT COUNT(*) FROM memory_reflection_failures").fetchone()
    assert row == ("m-b",) and failures == (0,)


def test_record_failure_increments_then_resets_on_moved_watermark(tmp_path: Path) -> None:
    store = _store(tmp_path)
    _chat(tmp_path, "chat")
    assert store.record_failure("chat", QUIET_AGO, "", QUIET_AGO, "m-b", NOW) == 1
    assert store.record_failure("chat", QUIET_AGO, "", QUIET_AGO, "m-c", NOW) == 2
    moved = QUIET_AGO + timedelta(hours=1)
    assert store.record_failure("chat", moved, "m-c", None, None, NOW) == 1
