"""Review 400, item 1: the hold stops scheduled slots that already wait."""

from datetime import UTC, datetime
from pathlib import Path

from maxd.api.scheduled_queue import QueueItem, ScheduledQueue
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import initialize_database
from maxd.store.chat_queue import claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import enqueue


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
