"""Memory reflection slice 1: schema, launcher ownership, filters.

The reflection pass learns from quiet chats (lead decision, task 404
note): its run has no conversation, the launcher owns it like every
other run, and it never reaches the owner-facing Activity feed or
owner recovery. Slice 1 ships the seam only; the work callable is a
stub until the trigger and prompt slices land.
"""

import asyncio
import logging
import sqlite3
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.run_launch import EngineClosing, RunLauncher
from maxd.api.run_limits import RUN_LIMITS, RunLimits, limit_seconds, timed_out_message
from maxd.api.run_reflection import MemoryBackgroundRuns
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import Done
from maxd.recovery import interrupted_runs, recover_interrupted_runs
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore, connect, db, migrations
from maxd.store.activity import ActivityStore
from maxd.store.approvals import ApprovalStore
from support.run_resume import TurnProvider, wait_idle
from support.run_stop import HeldProvider, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS


def _limits() -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=(0.0, 0.0, 0.0),
    )


def _launcher(settings: Settings) -> RunLauncher:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    return RunLauncher(
        settings,
        TurnProvider([]),
        lambda: None,
        None,
        broker,
        _limits(),
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


def _held() -> tuple[asyncio.Event, asyncio.Event, Callable[[Run], Awaitable[None]]]:
    started = asyncio.Event()
    release = asyncio.Event()

    async def work(run: Run) -> None:
        started.set()
        await release.wait()

    return started, release, work


def _messages(settings: Settings) -> int:
    with connect(settings.database_path) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0])


def test_migration_backfills_watermark_and_makes_runs_conversation_nullable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Old conversations must not be reflected after the upgrade."""
    with sqlite3.connect(":memory:") as connection:
        with monkeypatch.context() as earlier:
            # Task 544's migration is keyed: a store from before it has
            # every numbered migration and none of the keyed ones.
            earlier.setattr(
                migrations,
                "KEYED",
                tuple(m for m in migrations.KEYED if "memory_reflection_runs" not in m.id),
            )
            db.migrate(connection)
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('old', NULL, 't0')"
        )
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('empty', NULL, 't1')"
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m1', 'old', 'user', 'first', 't2')"
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m2', 'old', 'assistant', 'reply', 't3')"
        )
        # Same timestamp, ids either side of m2, plus a higher id at an
        # earlier timestamp: the watermark pair orders by timestamp
        # first, then id, so the backfill must land on ('t3', 'm3').
        for message_id, created_at in (("zz", "t2"), ("m0", "t3"), ("m3", "t3")):
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at)"
                " VALUES (?, 'old', 'user', 'same stamp', ?)",
                (message_id, created_at),
            )
        # Rowids out of id order: run_resume and the chat queue order by
        # relative rowid, so the rebuild must preserve them (review).
        connection.execute(
            "INSERT INTO runs (rowid, id, conversation_id, status, created_at, finished_at,"
            " approval_mode, provider, schedule_id, chat_started, prompt_version,"
            " steered_into, activity_title, activity_outcome, activity_narrative)"
            " VALUES (10, 'r1', 'old', 'done', 't2', 't3', 'ask_risky', 'p', NULL, 1, 7,"
            " NULL, 'kept', 'done well', 'it worked')"
        )
        connection.execute(
            "INSERT INTO runs (rowid, id, conversation_id, status, created_at, steered_into)"
            " VALUES (5, 'r2', 'old', 'done', 't3', 'r1')"
        )
        # Kind backfill cases: scheduled by schedule_id, tidy/ideas by
        # the engine conversation's title_kind, other engine runs as
        # private text jobs, plain chats as chat.
        for conv_id, kind, title_kind in (
            ("sched", "schedule", "literal"),
            ("tidy", "engine", "memory_tidy"),
            ("ideas", "engine", "ideas"),
            ("engine-other", "engine", "literal"),
        ):
            connection.execute(
                "INSERT INTO conversations (id, title, created_at, kind, title_kind)"
                " VALUES (?, NULL, 't0', ?, ?)",
                (conv_id, kind, title_kind),
            )
        for run_id, conv_id, schedule_id in (
            ("r-sched", "sched", "schedule-1"),
            ("r-tidy", "tidy", None),
            ("r-ideas", "ideas", None),
            ("r-engine", "engine-other", None),
        ):
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id)"
                " VALUES (?, ?, 'done', 't2', ?)",
                (run_id, conv_id, schedule_id),
            )
        connection.commit()

        db.migrate(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (migrations.known_count(),)
        watermarks = {
            row[0]: (row[1], row[2])
            for row in connection.execute(
                "SELECT id, memory_reflected_at, memory_reflected_message_id FROM conversations"
            )
        }
        # Newest message for a conversation with messages, as a
        # (created_at, id) pair; its own creation stamp and no id when
        # it has none, so nothing old is reflected.
        assert watermarks["old"] == ("t3", "m3") and watermarks["empty"] == ("t1", None)
        assert watermarks["tidy"] == ("t0", None)  # no messages: creation stamp
        # The pair comparison the selection slices must use: a message
        # sharing the watermark timestamp is still examined when its id
        # sorts after the watermark id, and never when it sorts before
        # or equal -- so a same-timestamp message deferred by a cap is
        # picked up by the next pass instead of being lost.
        for message_id in ("m25", "m4"):
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at)"
                " VALUES (?, 'old', 'user', 'deferred', 't3')",
                (message_id,),
            )
        unexamined = [
            row[0]
            for row in connection.execute(
                "SELECT id FROM messages WHERE conversation_id = 'old'"
                " AND (created_at, id) > ("
                "   SELECT memory_reflected_at,"
                "          COALESCE(memory_reflected_message_id, '')"
                "   FROM conversations WHERE id = 'old')"
                " ORDER BY created_at, id"
            )
        ]
        assert unexamined == ["m4"]
        # The NULL-id case of the same contract: 'empty' backfilled to
        # ('t1', NULL), so a message arriving at that stamp must be
        # returned by the pair query -- which only holds with the
        # COALESCE, as a raw row-value comparison against NULL yields
        # NULL and would silently skip it.
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('e1', 'empty', 'user', 'at the watermark stamp', 't1')"
        )
        unexamined_empty = [
            row[0]
            for row in connection.execute(
                "SELECT id FROM messages WHERE conversation_id = 'empty'"
                " AND (created_at, id) > ("
                "   SELECT memory_reflected_at,"
                "          COALESCE(memory_reflected_message_id, '')"
                "   FROM conversations WHERE id = 'empty')"
                " ORDER BY created_at, id"
            )
        ]
        assert unexamined_empty == ["e1"]
        kept = connection.execute(
            "SELECT conversation_id, status, finished_at, approval_mode, provider,"
            " chat_started, prompt_version, activity_title, activity_outcome,"
            " activity_narrative FROM runs WHERE id = 'r1'"
        ).fetchone()
        assert kept == (
            "old",
            "done",
            "t3",
            "ask_risky",
            "p",
            1,
            7,
            "kept",
            "done well",
            "it worked",
        )
        rowids = dict(connection.execute("SELECT id, rowid FROM runs").fetchall())
        assert rowids["r1"] == 10 and rowids["r2"] == 5
        assert connection.execute("SELECT steered_into FROM runs WHERE id = 'r2'").fetchone() == (
            "r1",
        )
        # runs.kind backfilled from what the store knew (lead decision:
        # kind is the discriminator, never a NULL conversation).
        kinds = dict(connection.execute("SELECT id, kind FROM runs").fetchall())
        assert kinds == {
            "r1": "chat",
            "r2": "chat",
            "r-sched": "scheduled",
            "r-tidy": "tidy",
            "r-ideas": "text_job",
            "r-engine": "text_job",
        }
        # A reflection run row carries no conversation and names its
        # kind; the review kind sharing its slot is admitted too, and
        # an unknown kind is refused by the CHECK.
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, kind)"
            " VALUES ('reflect', NULL, 'running', 't4', 'memory_reflection')"
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, kind)"
            " VALUES ('review', NULL, 'running', 't4', 'memory_review')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at, kind)"
                " VALUES ('bogus', NULL, 'running', 't4', 'whatever')"
            )
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'runs'"
            )
        }
        assert {"runs_status_conversation", "runs_conversation_created"} <= indexes
        # The rebuild must not take the retired-skill-body trigger with it.
        assert connection.execute(
            "SELECT COUNT(*) FROM sqlite_master"
            " WHERE type = 'trigger' AND name = 'skill_release_retired_body'"
        ).fetchone() == (1,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        # The bookkeeping tables the later slices count in.
        # The failure row stores the failed selection's advance target.
        connection.execute(
            "INSERT INTO memory_reflection_failures"
            " (conversation_id, watermark, watermark_message_id, examined_through,"
            " examined_through_message_id, failures, last_failed_at)"
            " VALUES ('old', 't3', 'm3', 't3', 'm4', 1, 't4')"
        )
        assert connection.execute(
            "SELECT watermark, watermark_message_id, examined_through,"
            " examined_through_message_id"
            " FROM memory_reflection_failures WHERE conversation_id = 'old'"
        ).fetchone() == ("t3", "m3", "t3", "m4")
        connection.execute(
            "INSERT INTO memory_reflection_days (day, passes, updated_at)"
            " VALUES ('2026-12-15', 1, 't4')"
        )
        # A deleted conversation takes its failure count with it.
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('gone', NULL, 't1')"
        )
        connection.execute(
            "INSERT INTO memory_reflection_failures"
            " (conversation_id, watermark, failures, last_failed_at)"
            " VALUES ('gone', 't1', 2, 't4')"
        )
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("DELETE FROM conversations WHERE id = 'gone'")
        assert connection.execute(
            "SELECT COUNT(*) FROM memory_reflection_failures WHERE conversation_id = 'gone'"
        ).fetchone() == (0,)
        # Shadow 'proposed' rows are admitted; an unknown state still refuses.
        connection.execute(
            "INSERT INTO memory_changes (batch_id, state, actor, op, key_hash,"
            " file_before_sha256, file_after_sha256, created_at)"
            " VALUES ('b', 'proposed', 'reflection', 'add', 'k', 'a', 'b', 't4')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO memory_changes (batch_id, state, actor, op, key_hash,"
                " file_before_sha256, file_after_sha256, created_at)"
                " VALUES ('b', 'guessed', 'reflection', 'add', 'k', 'a', 'b', 't4')"
            )


def test_reflection_limit_is_120_seconds() -> None:
    assert limit_seconds(RUN_LIMITS, "memory_reflection") == 120
    assert "2 minutes" in timed_out_message("memory_reflection")


def test_reflection_run_finishes_without_a_conversation_or_reply(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        launcher = _launcher(settings)
        run_id = launcher.memory_reflection()
        assert run_id is not None
        await wait_idle(launcher)
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None
        assert run.conversation_id is None
        assert run.kind == "memory_reflection"
        assert run.status == "done"
        assert _messages(settings) == 0
        events = RunStore(settings.database_path).list_events(run_id, 0)
        assert [event.type for event in events] == ["done"]
        await launcher.close()

    asyncio.run(scenario())


def test_only_one_reflection_run_at_a_time(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        launcher = _launcher(settings)
        started, release, work = _held()
        first = launcher.memory_reflection(work)
        assert first is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await started.wait()
        assert launcher.memory_reflection(work) is None
        release.set()
        await wait_idle(launcher)
        second = launcher.memory_reflection()
        assert second is not None and second != first
        await wait_idle(launcher)
        await launcher.close()

    asyncio.run(scenario())


def test_stop_and_stop_all_end_a_reflection_run(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        launcher = _launcher(settings)
        started, _release, work = _held()
        run_id = launcher.memory_reflection(work)
        assert run_id is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await started.wait()
        assert await launcher.stop(run_id, reason="owner") == "stopped"
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "error"
        assert _messages(settings) == 0

        started2, _release2, work2 = _held()
        other = launcher.memory_reflection(work2)
        assert other is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await started2.wait()
        assert await launcher.stop_all() == [other]
        run = RunStore(settings.database_path).get_run(other)
        assert run is not None and run.status == "error"
        assert _messages(settings) == 0
        await launcher.close()

    asyncio.run(scenario())


def test_shutdown_refuses_and_cancels_reflection(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        launcher = _launcher(settings)
        started, _release, work = _held()
        run_id = launcher.memory_reflection(work)
        assert run_id is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await started.wait()
        launcher.begin_closing()
        with pytest.raises(EngineClosing):
            launcher.memory_reflection()
        await launcher.close()
        # Shutdown cancels the task and writes no ending, exactly like a
        # chat run; startup recovery marks the row (see recovery test).
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "running"

    asyncio.run(scenario())


def test_activity_and_recovery_filter_reflection_runs(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    RunStore(settings.database_path).initialize()
    conversation = ConversationStore(settings.database_path).create_conversation(None)
    runs = RunStore(settings.database_path)
    chat = runs.create_run(conversation.id)
    runs.finish_existing_run(chat, Done(), "hello")
    reflection = runs.create_run(None, "memory_reflection")
    runs.finish_existing_run(reflection, Done(), "")
    # Kind is the discriminator, not the NULL conversation: a review
    # row that (hypothetically) names a conversation is still filtered.
    review = runs.create_run(conversation.id, "memory_review")
    runs.finish_existing_run(review, Done(), "")
    items = ActivityStore(settings.database_path).list_items_with_running(10)
    assert [item.id for item in items] == [chat.id]
    # The finished-only list (the _FINISHED_OR_WAITING query) filters too.
    finished = ActivityStore(settings.database_path).list_items(10)
    assert [item.id for item in finished] == [chat.id]

    in_flight_chat = runs.create_run(conversation.id)
    in_flight_reflection = runs.create_run(None, "memory_reflection")
    in_flight_review = runs.create_run(conversation.id, "memory_review")
    picked = interrupted_runs(runs.list_in_flight())
    assert [run.id for run in picked] == [in_flight_chat.id]
    recovered = recover_interrupted_runs(runs, logging.getLogger("maxd.test.reflection"))
    # Only the owner's run counts as recovered; the reflection row is
    # still marked terminal so it cannot wedge the in-flight list, and
    # neither gains a reply message for the reflection.
    assert recovered == 1
    for run_id in (in_flight_chat.id, in_flight_reflection.id, in_flight_review.id):
        stored = runs.get_run(run_id)
        assert stored is not None and stored.status == "error"
    with connect(settings.database_path) as connection:
        replies = connection.execute(
            "SELECT COUNT(*) FROM messages WHERE run_id = ?", (in_flight_reflection.id,)
        ).fetchone()[0]
    assert replies == 0


def test_no_reflection_pass_starts_during_stop_all(tmp_path: Path) -> None:
    """Stop-all cancels in flight and starts none (task text; review):
    a pass started while stop-all is still stopping a chat run would
    escape its snapshot and keep running after Stop everything."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"hold"}, False, True)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversation = ConversationStore(settings.database_path).create_conversation("x")
        chat = launcher.interactive(conversation.id, "hold", None, ())
        assert chat is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await provider.started("hold").wait()
        stopping = asyncio.create_task(launcher.stop_all())
        try:
            # The chat run's cancellation is held, so stop-all is mid-flight.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await provider.cancelled.wait()
            assert launcher.memory_reflection() is None
            with connect(settings.database_path) as connection:
                assert connection.execute(
                    "SELECT COUNT(*) FROM runs WHERE kind = 'memory_reflection'"
                ).fetchone() == (0,)
        finally:
            provider.release_all()
        assert await stopping == [chat]
        # Once stop-all is over, a pass may start again.
        run_id = launcher.memory_reflection()
        assert run_id is not None
        await wait_idle(launcher)
        await launcher.close()

    asyncio.run(scenario())


def test_reflection_work_raising_ends_the_row_as_a_crash(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        launcher = _launcher(settings)

        async def work(run: Run) -> None:
            raise RuntimeError("pass blew up")

        run_id = launcher.memory_reflection(work)
        assert run_id is not None
        await wait_idle(launcher)
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "error"
        events = RunStore(settings.database_path).list_events(run_id, 0)
        assert [event.type for event in events] == ["error"]
        assert _messages(settings) == 0
        await launcher.close()

    asyncio.run(scenario())


def test_reflection_spawn_failure_ends_the_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review: a spawn failure after the row commits must not leave it
    in flight until a restart, exactly as ``_start`` handles it."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        launcher = _launcher(settings)

        def failing(coro: object, **kwargs: object) -> asyncio.Task[None]:
            raise RuntimeError("cannot spawn")

        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "create_task", failing)
            with pytest.raises(RuntimeError, match="cannot spawn"):
                launcher.memory_reflection()
        with connect(settings.database_path) as connection:
            rows = connection.execute(
                "SELECT status FROM runs WHERE kind = 'memory_reflection'"
            ).fetchall()
        assert rows == [("error",)]
        run_id = launcher.memory_reflection()
        assert run_id is not None
        await wait_idle(launcher)
        await launcher.close()

    asyncio.run(scenario())


def test_active_runs_route_filters_reflection_runs(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("phone")
    conversation = ConversationStore(settings.database_path).create_conversation(None)
    runs = RunStore(settings.database_path)
    chat = runs.create_run(conversation.id)
    runs.create_run(None, "memory_reflection")
    client = cast(httpx.Client, TestClient(app))
    response = client.get(
        "/v1/runs/active",
        headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [chat.id]


def test_reflection_and_review_share_one_single_flight_slot(tmp_path: Path) -> None:
    """Lead decision: review and reflection serialize under one slot.

    Flake found by the landq GitHub gate (CI-CD thread, 2026-12-17):
    the test polled the first run's row leaving ``running`` and then
    called ``start``, but the row is finalized in a thread before the
    pass task ends, so the slot could still be held and ``start``
    returned ``None``. Wait on the spawned task, the event that frees
    the slot, not on the row.
    """

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        RunStore(settings.database_path).initialize()
        tasks: list[asyncio.Task[None]] = []

        def spawn(run: Run, coro: object, kind: str) -> asyncio.Task[None]:
            task = asyncio.create_task(coro)  # type: ignore[arg-type]
            tasks.append(task)
            return task

        slot = MemoryBackgroundRuns(settings.database_path, spawn, lambda: False)  # type: ignore[arg-type]
        started, release, work = _held()
        first = slot.start("memory_reflection", work)
        assert first is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await started.wait()
        assert slot.start("memory_review", work) is None
        assert slot.start("memory_reflection", work) is None
        release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await tasks[0]
        second = slot.start("memory_review")
        assert second is not None
        stored = RunStore(settings.database_path).get_run(second)
        assert stored is not None and stored.kind == "memory_review"
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await asyncio.gather(*tasks)

    asyncio.run(scenario())


def test_the_slot_frees_when_the_work_ends_not_when_the_row_finalizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass whose work is done no longer holds the slot (task 947).

    The finalize write is held open with an event, forcing the exact
    interleaving behind the landq gate flake (CI-CD thread,
    2026-12-17): work finished, row not yet final. The next pass must
    start; only the work is single-flight, not the row write.
    """
    settings = Settings(data_dir=tmp_path)
    RunStore(settings.database_path).initialize()
    entered = threading.Event()
    let_finalize = threading.Event()
    finish = RunStore.finish_existing_run
    calls = 0

    def held_finish(self: RunStore, run: Run, event: Done, reply: str) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            let_finalize.wait(HANG_GUARD_SECONDS)
        return finish(self, run, event, reply)

    monkeypatch.setattr(RunStore, "finish_existing_run", held_finish)

    async def scenario() -> None:
        tasks: list[asyncio.Task[None]] = []

        def spawn(run: Run, coro: object, kind: str) -> asyncio.Task[None]:
            task = asyncio.create_task(coro)  # type: ignore[arg-type]
            tasks.append(task)
            return task

        slot = MemoryBackgroundRuns(settings.database_path, spawn, lambda: False)  # type: ignore[arg-type]
        first = slot.start("memory_reflection")
        assert first is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await asyncio.to_thread(entered.wait)
        second = slot.start("memory_review")
        let_finalize.set()
        assert second is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await asyncio.gather(*tasks)

    asyncio.run(scenario())
