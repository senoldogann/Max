"""Review 400, item 1: the hold stops scheduled slots that already wait."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api.run_scheduled import scheduler_held
from maxd.api.scheduled_queue import QueueItem, ScheduledQueue
from maxd.providers.base import Done, Error
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore, RunStore, connect, initialize_database
from maxd.store.chat_queue import (
    accept_chat_message,
    claim_next_chat_message,
    finish_chat_message,
)
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import enqueue
from maxd.store.run_resume import claim_manual_resume


def _due(path: Path) -> DueSlot:
    at = datetime.fromisoformat("2026-12-10T09:00:00Z")
    schedule = ScheduleStore(path).create(
        ScheduleSpec(prompt="Summarize", kind="once", run_at=at, approval_mode="full_auto"),
        datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
    )
    return DueSlot(schedule, at)


def test_a_run_ending_does_not_start_the_slot_that_waited_behind_it(tmp_path: Path) -> None:
    """The blocker: with the hold on, a finished run started the next slot."""
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    due = _due(db)
    launched: list[datetime] = []
    holding = False

    def launch(item: QueueItem) -> None:
        assert isinstance(item, DueSlot)
        launched.append(item.at)

    queue = ScheduledQueue(1, launch, lambda: False, lambda: holding)
    queue.track("run-1")
    queue.offer(due)
    assert launched == [], "a slot started with no place free"

    holding = True
    queue.ended("run-1")
    assert launched == [], "a waiting slot started while the hold was on"

    holding = False
    queue.drain()
    assert launched == [due.at], "the held slot was lost when the hold lifted"


def test_a_scheduled_row_waits_in_its_chat_while_the_hold_is_on(tmp_path: Path) -> None:
    """A scheduled run already queued in its home chat must not start either."""
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    run = enqueue(db, _scheduled_message(db))
    assert run is not None

    assert (
        claim_next_chat_message(db, run.require_conversation_id(), include_scheduled=False) is None
    )

    claimed = claim_next_chat_message(db, run.require_conversation_id())
    assert claimed is not None and claimed.id == run.id


def _scheduled_message(db: Path):
    """The message run the schedule's due slot stores in its home chat."""
    from maxd.store.run_queue import MessageRun

    due = _due(db)
    return MessageRun(None, due.schedule.prompt, due.schedule.provider, "full_auto", due)


@pytest.mark.parametrize("resume", [False, True])
def test_hold_committed_between_preread_and_claim(
    tmp_path: Path, monkeypatch: MonkeyPatch, resume: bool
) -> None:
    """Dot #752 review (task 841): a stale unheld read let a scheduled row claim."""
    db = tmp_path / "test.sqlite"
    runs = RunStore(db)
    runs.initialize()
    scheduled = enqueue(db, _scheduled_message(db))
    assert scheduled is not None
    chat = scheduled.require_conversation_id()
    scheduled_id = scheduled.id
    if resume:
        first = claim_next_chat_message(db, chat)
        assert first is not None and first.id == scheduled.id
        assert runs.try_end_run(scheduled.id, Error("interrupted", "cut off"))
        resumed = claim_manual_resume(db, scheduled.id, "Continue.", "claude-subscription")
        assert resumed is not None
        scheduled_id = resumed

    owner_id = accept_chat_message(db, chat, "Owner follow-up", "claude-subscription", None)
    assert owner_id is not None
    schedules = ScheduleStore(db)

    # The launcher's real pre-read has happened; pause on a separate connection
    # before the claim opens its transaction.
    include_scheduled = not scheduler_held(db)
    assert include_scheduled
    with monkeypatch.context() as claim_scope:
        commits = _hold_before_claim(claim_scope, schedules)
        claimed = claim_next_chat_message(db, chat, include_scheduled=include_scheduled)

    assert commits == [True] and schedules.scheduler_hold().paused
    assert claimed is not None
    assert claimed.id == owner_id, "a scheduled row claimed after Hold committed"
    queued = runs.get_run(scheduled_id)
    assert queued is not None and queued.status == "queued"
    assert queued.schedule_id == scheduled.schedule_id
    assert finish_chat_message(db, claimed, Done(), "Owner answer")
    assert claim_next_chat_message(db, chat, reserved_schedules=(scheduled_id,)) is None

    schedules.set_scheduler_hold(False)
    released = claim_next_chat_message(db, chat, reserved_schedules=(scheduled_id,))
    assert released is not None and released.id == scheduled_id
    assert released.approval_mode == scheduled.approval_mode


def test_hold_does_not_block_an_ordinary_owner_resume(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    runs = RunStore(db)
    runs.initialize()
    chat = ConversationStore(db).create_conversation("Owner chat").id
    original = accept_chat_message(db, chat, "Owner turn", "claude-subscription", None)
    assert original is not None
    started = claim_next_chat_message(db, chat)
    assert started is not None and started.id == original
    assert runs.try_end_run(original, Error("interrupted", "cut off"))
    ScheduleStore(db).set_scheduler_hold(True)
    resumed = claim_manual_resume(db, original, "Continue.", "claude-subscription")
    assert resumed is not None

    claimed = claim_next_chat_message(db, chat, include_scheduled=not scheduler_held(db))
    assert claimed is not None and claimed.id == resumed
    assert claimed.schedule_id is None


def _hold_before_claim(monkeypatch: MonkeyPatch, schedules: ScheduleStore) -> list[bool]:
    commits: list[bool] = []

    def connect_after_hold(path: Path) -> sqlite3.Connection:
        commits.append(schedules.set_scheduler_hold(True).paused)
        return connect(path)

    monkeypatch.setattr("maxd.store.chat_queue.connect", connect_after_hold)
    return commits
