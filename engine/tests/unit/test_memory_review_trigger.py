"""Review trigger (546 slice 3): decide/reserve/backup/dispatch/finish
against real files, writer and state tables; scripted provider and a
fake launcher dispatch. Dormant in production until the wiring layer."""

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.engine_closing import EngineClosing
from maxd.memory import MemoryFiles
from maxd.memory.entries import Op
from maxd.memory.review import PolicyResult
from maxd.memory.review_pass import ReviewPassError
from maxd.memory.review_trigger import MemoryReview, ReviewWork, wire_memory_review
from maxd.memory.writer import MemoryWriter
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    ProviderEvent,
    TextDelta,
)
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_review_state import MemoryReviewStateStore

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
BUDGET = 220
OVER = (
    "# Memory\n\n## About you\n\n- "
    + "Lives in Helsinki and works on many long projects. " * 6
    + "_said · 2026-12-01 · home-city_\n"
)
LOOSE = "# Memory\n\n- Loose fact. _said · 2026-12-01 · loose-fact_\n"
DDL = """
CREATE TABLE memory_review_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_finished_at TEXT, loose_fingerprint TEXT);
CREATE TABLE memory_review_days (
    day TEXT PRIMARY KEY NOT NULL,
    passes INTEGER NOT NULL DEFAULT 0 CHECK (passes >= 0),
    updated_at TEXT NOT NULL);
"""


class _Provider:
    def __init__(self, events: list[ProviderEvent]) -> None:
        self._events = events
        self.calls = 0

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        self.calls += 1
        assert mcp is None
        for event in self._events:
            yield event


class _Dispatch:
    """The launcher seam: records work, answers as configured."""

    def __init__(self, answer: str | None = "run-1") -> None:
        self.answer = answer
        self.error: Exception | None = None
        self.work: list[ReviewWork] = []

    def __call__(self, work: ReviewWork) -> str | None:
        if self.error is not None:
            raise self.error
        self.work.append(work)
        return self.answer


class _Rig:
    def __init__(
        self,
        tmp_path: Path,
        memory: str = OVER,
        policy: PolicyResult = "allow",
        events: list[ProviderEvent] | None = None,
    ) -> None:
        templates = tmp_path / "defaults"
        templates.mkdir(parents=True, exist_ok=True)
        (templates / "SOUL.md").write_text("soul\n", encoding="utf-8")
        (templates / "MEMORY.md").write_text(memory, encoding="utf-8")
        self.data_dir = tmp_path / "data"
        self.files = MemoryFiles(self.data_dir, templates)
        self.files.ensure_seeded()
        db = self.data_dir / "maxd.sqlite3"
        self.writer = MemoryWriter(
            self.files,
            MemoryHistoryStore(db),
            tmp_path / "backups",
            now=lambda: NOW,
            crash=lambda point: None,
        )
        with sqlite3.connect(db) as conn:
            conn.executescript(DDL)
        self.state = MemoryReviewStateStore(db)
        self.provider = _Provider(events or [TextDelta('{"ops": []}'), Done()])
        self.dispatch = _Dispatch()
        self.clock = [NOW]
        self.review = MemoryReview(
            data_dir=self.data_dir,
            files=self.files,
            writer=self.writer,
            provider=self.provider,
            state=self.state,
            policy=lambda: policy,
            dispatch=self.dispatch,
            refuse=lambda: None,
            now=lambda: self.clock[0],
            budget_bytes=BUDGET,
        )

    def backups(self) -> list[Path]:
        return list((self.data_dir / "memory-backups").glob("MEMORY-*.md"))


def test_over_budget_starts_backs_up_reserves_and_finishes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = _Rig(tmp_path)
    assert len(OVER.encode()) > BUDGET
    rig.review.changed(rig.files.snapshot("memory"))
    assert rig.review.in_flight and len(rig.dispatch.work) == 1
    assert len(rig.backups()) == 1  # backup before dispatch
    assert rig.state.read(NOW).passes_today == 1
    # A second change while in flight starts nothing; finish re-evaluates.
    rig.review.changed(rig.files.snapshot("memory"))
    assert len(rig.dispatch.work) == 1
    with caplog.at_level(logging.WARNING):
        asyncio.run(rig.dispatch.work[0]())
    assert not rig.review.in_flight
    assert rig.state.read(NOW).last_finished_at == NOW
    # Still over budget: 2c logged it exactly once, finish did not repeat.
    assert caplog.text.count("memory_over_budget") == 1


def test_loose_lines_start_once_per_set(tmp_path: Path) -> None:
    rig = _Rig(tmp_path, memory=LOOSE)
    rig.review.changed(rig.files.snapshot("memory"))
    assert len(rig.dispatch.work) == 1
    asyncio.run(rig.dispatch.work[0]())
    rig.clock[0] = NOW + timedelta(minutes=11)  # past the cooldown
    rig.review.changed(rig.files.snapshot("memory"))
    assert len(rig.dispatch.work) == 1  # same loose set: reviewed already


@pytest.mark.parametrize("policy", ["ask", "block"])
def test_policy_skip_takes_no_backup_and_no_count(
    tmp_path: Path, policy: PolicyResult, caplog: pytest.LogCaptureFixture
) -> None:
    rig = _Rig(tmp_path, policy=policy)
    with caplog.at_level(logging.INFO):
        rig.review.changed(rig.files.snapshot("memory"))
    assert rig.dispatch.work == [] and rig.backups() == []
    assert rig.state.read(NOW).passes_today == 0
    assert "memory_review_skipped_by_policy" in caplog.text


def test_daily_cap_and_cooldown_skip(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    assert rig.state.reserve(NOW, None, 2) is not None
    assert rig.state.reserve(NOW, None, 2) is not None
    rig.review.changed(rig.files.snapshot("memory"))
    assert rig.dispatch.work == [] and rig.backups() == []

    rig2 = _Rig(tmp_path / "second")
    rig2.state.finish(NOW - timedelta(minutes=3))

    async def scenario() -> None:
        rig2.review.attach(asyncio.get_running_loop())
        rig2.review.changed(rig2.files.snapshot("memory"))
        assert rig2.dispatch.work == []
        assert rig2.review.recheck_armed

    asyncio.run(scenario())


def test_busy_dispatch_releases_the_reservation(tmp_path: Path) -> None:
    rig = _Rig(tmp_path, memory=LOOSE)
    rig.dispatch.answer = None  # reflection holds the shared slot
    rig.review.changed(rig.files.snapshot("memory"))
    assert not rig.review.in_flight
    state = rig.state.read(NOW)
    assert state.passes_today == 0 and state.loose_fingerprint is None


def test_unknown_launch_failure_keeps_count_and_stamps_finish(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.dispatch.error = RuntimeError("spawn broke")
    rig.review.changed(rig.files.snapshot("memory"))
    assert not rig.review.in_flight
    state = rig.state.read(NOW)
    assert state.passes_today == 1 and state.last_finished_at == NOW


def test_closing_refusal_releases_and_starts_nothing(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.dispatch.error = EngineClosing()
    rig.review.changed(rig.files.snapshot("memory"))
    assert rig.state.read(NOW).passes_today == 0
    assert rig.state.read(NOW).last_finished_at is None


def test_provider_failure_finish_logs_over_budget_and_stamps(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    rig = _Rig(tmp_path, events=[Error("transient", "nope")])
    rig.review.changed(rig.files.snapshot("memory"))
    with caplog.at_level(logging.WARNING), pytest.raises(ReviewPassError):
        asyncio.run(rig.dispatch.work[0]())
    assert not rig.review.in_flight
    assert rig.state.read(NOW).last_finished_at == NOW
    assert rig.state.read(NOW).passes_today == 1  # reserved count stands
    assert caplog.text.count("memory_over_budget") == 1  # finish owns it here


def test_wired_owner_save_and_chat_write_trigger_review(tmp_path: Path) -> None:
    rig = _Rig(
        tmp_path, memory="# Memory\n\n## About you\n\n- Short. _said · 2026-12-01 · home-city_\n"
    )

    async def scenario() -> None:
        wire_memory_review(rig.writer, rig.review, asyncio.get_running_loop())
        # Owner save over budget: the gap the old tidy never covered.
        base = rig.files.snapshot("memory").sha256
        rig.writer.owner_save("memory", OVER, base)
        await asyncio.sleep(0)  # marshalled onto the loop
        assert len(rig.dispatch.work) == 1
        await rig.dispatch.work[0]()
        # Chat write after the cooldown triggers again.
        rig.clock[0] = NOW + timedelta(minutes=11)
        op = Op(kind="add", key="new-fact", text="New fact.", section="About you",
                source="said", evidence_at=NOW)  # fmt: skip
        outcome = rig.writer.apply((op,), actor="chat", owner_messages=(), copy_keys=None)
        assert outcome.applied.rows
        await asyncio.sleep(0)
        assert len(rig.dispatch.work) == 2

    asyncio.run(scenario())


def test_tidy_finish_after_seed_honors_cooldown(tmp_path: Path) -> None:
    rig = _Rig(tmp_path)
    rig.state.finish(NOW - timedelta(hours=2))  # the migration seed
    review = MemoryReview(
        data_dir=rig.data_dir,
        files=rig.files,
        writer=rig.writer,
        provider=rig.provider,
        state=rig.state,
        policy=lambda: "allow",
        dispatch=rig.dispatch,
        refuse=lambda: None,
        tidy_last_finished=lambda: NOW - timedelta(minutes=3),
        now=lambda: NOW,
        budget_bytes=BUDGET,
    )
    review.changed(rig.files.snapshot("memory"))
    assert rig.dispatch.work == []  # the later tidy finish governs
    assert rig.state.read(NOW).last_finished_at == NOW - timedelta(minutes=3)
