"""Task 183: migration 15, folded search, summaries and the SSE wake-up."""

import asyncio
import importlib.util
import logging
import sqlite3
import threading
from pathlib import Path
from types import ModuleType

import pytest

from maxd.api.run_execute import persist_event
from maxd.approvals.types import ApprovalRequest
from maxd.providers.base import Error, RunEvent, TextDelta
from maxd.store import ConversationStore, RunStore, db, migrations, search_backfill
from maxd.store.approvals import ApprovalStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_wake import RunChangeWaiter, notify_run_changed
from support.waits import HANG_GUARD_SECONDS

#: A fallback poll past the hang guard: a wait that returns before the guard
#: fires was woken, however long a loaded machine took to deliver the wake.
_FALLBACK_PAST_GUARD = 10 * HANG_GUARD_SECONDS


def _version(path: Path) -> int:
    with sqlite3.connect(path) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def test_migration_15_backfills_folded_search_and_indexes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:14])
    # One row per batch, so the backfill crosses batch boundaries.
    monkeypatch.setattr(search_backfill, "_BATCH", 1)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at)"
            " VALUES ('chat', 'İSTANBUL planı', '2026-12-11')"
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m1', 'chat', 'user', 'IĞDIR ve İSTANBUL', '2026-12-11')"
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m2', 'chat', 'assistant', 'Zebra', '2026-12-11')"
        )
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)

    assert _version(path) == migrations.known_count()
    with sqlite3.connect(path) as connection:
        indexes = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'index'")
        }
        assert {
            "messages_conversation_created",
            "runs_conversation_created",
            "run_events_run_id",
        } <= indexes
        assert connection.execute(
            "SELECT title_search, title_search_tr FROM conversations"
        ).fetchone() == ("i̇stanbul planı", "istanbul planı")
        assert connection.execute(
            "SELECT search_text, search_text_tr FROM messages ORDER BY id"
        ).fetchall() == [("iğdir ve i̇stanbul", "ığdır ve istanbul"), ("zebra", "zebra")]
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)

    store = ConversationStore(path)
    assert [item.id for item in store.list_conversations("istanbul")] == ["chat"]
    assert [item.id for item in store.list_conversations("ığdır")] == ["chat"]
    assert [item.id for item in store.list_conversations("planı")] == ["chat"]
    assert [item.id for item in store.list_conversations("zebra")] == ["chat"]
    assert store.list_conversations("ankara") == []


def test_summaries_pick_first_user_last_message_and_origin(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    store = ConversationStore(path)
    chat = store.create_conversation(None)
    store.add_message(chat.id, "assistant", "system-ish first")
    store.add_message(chat.id, "user", "first question\nsecond line")
    store.add_message(chat.id, "assistant", "the answer")
    empty = store.create_conversation("empty")

    listed = store.list_conversations(None)
    assert [item.id for item in listed] == [chat.id]
    summary = listed[0]
    assert summary.display_title == "first question"
    assert summary.preview == "the answer"
    assert summary.origin == "chat"
    # A single empty conversation still reads back through the summary path.
    renamed = store.update_conversation(empty.id, "renamed İSTANBUL", None)
    assert renamed is not None and renamed.title == "renamed İSTANBUL"
    assert [item.id for item in store.list_conversations("istanbul")] == []
    store.add_message(empty.id, "user", "hello")
    assert [item.id for item in store.list_conversations("istanbul")] == [empty.id]


def test_initialize_runs_migrations_once_per_store_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    calls = 0
    real_migrate = db.migrate

    def counting_migrate(connection: sqlite3.Connection) -> None:
        nonlocal calls
        calls += 1
        real_migrate(connection)

    monkeypatch.setattr(db, "migrate", counting_migrate)
    db.initialize_database(path)
    db.initialize_database(path)
    ConversationStore(path).list_conversations(None)
    assert calls == 1


def test_terminal_errors_reads_each_run_once(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    conversations = ConversationStore(path)
    chat = conversations.create_conversation(None)
    runs = RunStore(path)
    failed = runs.create_run(chat.id)
    runs.append_event(failed.id, TextDelta("partial"))
    runs.append_event(failed.id, Error("transient", "first"))
    runs.append_event(failed.id, Error("interrupted", "last"))
    clean = runs.create_run(chat.id)

    errors = runs.terminal_errors([failed.id, clean.id, "missing"])
    assert list(errors) == [failed.id]
    assert errors[failed.id].message == "last"
    assert runs.terminal_errors([]) == {}


def test_append_event_wakes_a_registered_reader(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    runs = RunStore(path)
    run = runs.create_run(chat.id)

    async def scenario() -> None:
        with RunChangeWaiter(path, run.id) as waiter:
            writer = threading.Thread(target=lambda: runs.append_event(run.id, TextDelta("delta")))
            writer.start()
            # Only the wake can end this before the guard.
            await asyncio.wait_for(waiter.wait(_FALLBACK_PAST_GUARD), HANG_GUARD_SECONDS)
            writer.join()
        # A waiter for another run is not woken by this run's change.
        with RunChangeWaiter(path, "other") as waiter:
            notify_run_changed(path, run.id)
            await waiter.wait(0.05)

    asyncio.run(scenario())


def test_approval_cards_wake_the_runs_readers(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    run = enqueue(path, MessageRun(chat.id, "fixture", "claude-subscription", "full_auto", None))
    assert run is not None
    approvals = ApprovalStore(path)

    async def scenario() -> None:
        with RunChangeWaiter(path, run.id) as waiter:
            opened = approvals.open(
                ApprovalRequest(run.id, "browser_act", "send", "Send", {}, categories=("send",))
            )
            assert opened is not None
            # Only the wake can end this before the guard.
            await asyncio.wait_for(waiter.wait(_FALLBACK_PAST_GUARD), HANG_GUARD_SECONDS)
        with RunChangeWaiter(path, run.id) as waiter:
            approvals.expire(opened.id)
            await asyncio.wait_for(waiter.wait(_FALLBACK_PAST_GUARD), HANG_GUARD_SECONDS)

    asyncio.run(scenario())


def test_a_cancelled_run_waits_for_its_delta_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    runs = RunStore(path)
    run = runs.create_run(chat.id)
    entered = threading.Event()
    release = threading.Event()
    append = RunStore.append_event

    def slow_append(store: RunStore, run_id: str, event: RunEvent) -> int:
        entered.set()
        release.wait(5)
        return append(store, run_id, event)

    monkeypatch.setattr(RunStore, "append_event", slow_append)

    async def scenario() -> None:
        task = asyncio.ensure_future(persist_event(runs, run.id, TextDelta("late")))
        await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        await asyncio.sleep(0.05)
        # The stop path writes its terminal event only after the run task
        # has ended; that must not happen while the delta is committing.
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert runs.try_end_run(run.id, Error("interrupted", "Stopped."))

    asyncio.run(scenario())
    assert [event.type for event in runs.list_events(run.id, 0)] == ["text_delta", "error"]


def _benchmark_module() -> ModuleType:
    path = Path(__file__).parents[2] / "bench" / "store_hot_paths.py"
    spec = importlib.util.spec_from_file_location("store_hot_paths_bench", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_store_benchmark_seeds_an_active_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench = _benchmark_module()
    monkeypatch.setattr(bench, "CHATS", 4)
    monkeypatch.setattr(bench, "MESSAGES", 20)
    monkeypatch.setattr(bench, "EVENTS", 100)
    monkeypatch.setattr(bench, "LONG_CHAT_MESSAGES", 5)
    path = tmp_path / "maxd.sqlite3"
    _long_chat, run_id = bench._seed(path)
    run = RunStore(path).get_run(run_id)
    assert run is not None and run.status == "running" and run.finished_at is None
    assert RunStore(path).append_event(run_id, TextDelta("delta")) > 0


def test_a_dropped_event_log_names_its_type_not_its_content(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 349 review: a dropped tool_result must be diagnosable by type."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    runs = RunStore(path)
    run = runs.create_run(chat.id)
    assert runs.try_end_run(run.id, Error("interrupted", "Stopped."))

    with caplog.at_level(logging.WARNING, logger="maxd.api.run_stream"):
        asyncio.run(persist_event(runs, run.id, TextDelta("secret words")))

    records = [r for r in caplog.records if r.getMessage() == "run_event_dropped_after_terminal"]
    assert len(records) == 1
    assert records[0].__dict__["event_type"] == "text_delta"
    assert "secret words" not in caplog.text
