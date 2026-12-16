"""The owner's enabled-schedule quota counts only schedules that can still fire (task 734)."""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.schedules.models import ScheduleSpec
from maxd.schedules.rules import MAX_ENABLED_SCHEDULES
from maxd.store import ConversationStore, initialize_database
from maxd.store.agent_schedules import AgentScheduleRequest, AgentScheduleStore
from maxd.store.db import connect
from maxd.store.goals import ScheduleStore, TooManyEnabledSchedulesError

_NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)


def _once(index: int) -> ScheduleSpec:
    return ScheduleSpec(
        prompt=f"Remind me {index}",
        kind="once",
        run_at=datetime(2026, 12, 20, index % 24, index % 60, tzinfo=UTC),
        timezone="Europe/Helsinki",
        approval_mode="ask_risky",
    )


def _cron(index: int) -> ScheduleSpec:
    return ScheduleSpec(
        prompt=f"Task {index}",
        kind="cron",
        cron=f"{index % 60} {index % 24} * * *",
        timezone="Europe/Helsinki",
        approval_mode="ask_risky",
    )


def _database(tmp_path: Path) -> tuple[Path, str]:
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    chat = ConversationStore(db).create_conversation("chat")
    return db, chat.id


def _mark_fired(db: Path, schedule_id: str) -> None:
    with closing(connect(db)) as connection, connection:
        connection.execute("UPDATE schedules SET last_slot = run_at WHERE id = ?", (schedule_id,))


def test_completed_agent_one_offs_leave_room_for_the_owners_reminder(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 734): 20 fired agent one-offs stayed enabled
    and made the owner's first reminder fail with TooManyEnabledSchedulesError."""
    db, chat = _database(tmp_path)
    agent = AgentScheduleStore(db)
    for index in range(MAX_ENABLED_SCHEDULES):
        created = agent.create(AgentScheduleRequest(_once(index), chat, chat), _NOW)
        _mark_fired(db, created.id)
    assert agent.active_count() == 0
    assert all(schedule.enabled for schedule in ScheduleStore(db).list(None))
    reminder = ScheduleStore(db).create(_once(MAX_ENABLED_SCHEDULES), _NOW)
    assert reminder.enabled


def test_the_documented_active_limit_still_refuses(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 734): the fix must keep the owner's cap of 20."""
    assert MAX_ENABLED_SCHEDULES == 20
    db, _ = _database(tmp_path)
    store = ScheduleStore(db)
    fired = store.create(_once(0), _NOW)
    _mark_fired(db, fired.id)
    for index in range(1, MAX_ENABLED_SCHEDULES):
        store.create(_cron(index), _NOW)
    store.create(_once(MAX_ENABLED_SCHEDULES), _NOW)  # pending one-offs still count
    with pytest.raises(TooManyEnabledSchedulesError):
        store.create(_cron(MAX_ENABLED_SCHEDULES + 1), _NOW)
    with pytest.raises(TooManyEnabledSchedulesError):
        store.create(_once(MAX_ENABLED_SCHEDULES + 2), _NOW)
    assert len(store.list(None)) == MAX_ENABLED_SCHEDULES + 1
