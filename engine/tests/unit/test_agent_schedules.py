"""The agent's own schedules: the cap and the Ask Risky only rule (task 326)."""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.schedules.agent_rules import agent_cap_reached, cap_refusal
from maxd.schedules.models import ApprovalMode, ScheduleKind, ScheduleSpec
from maxd.schedules.rules import MAX_AGENT_SCHEDULES, MAX_ENABLED_SCHEDULES
from maxd.store import ConversationStore, initialize_database
from maxd.store.agent_schedules import (
    AgentScheduleRequest,
    AgentScheduleStore,
    FullAutoFromAgentError,
    TooManyAgentSchedulesError,
)
from maxd.store.db import connect
from maxd.store.goals import ScheduleStore

_NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)


def _spec(hour: int, mode: ApprovalMode = "ask_risky", kind: ScheduleKind = "cron") -> ScheduleSpec:
    if kind == "once":
        return ScheduleSpec(
            prompt=f"Once {hour}",
            kind="once",
            run_at=datetime(2026, 12, 20, hour % 24, tzinfo=UTC),
            timezone="Europe/Helsinki",
            approval_mode=mode,
        )
    return ScheduleSpec(
        prompt=f"Task {hour}",
        kind="cron",
        cron=f"0 {hour % 24} * * *",
        timezone="Europe/Helsinki",
        approval_mode=mode,
    )


def _setup(tmp_path: Path, chat_mode: ApprovalMode) -> tuple[Path, str]:
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    conversations = ConversationStore(db)
    chat = conversations.create_conversation("chat")
    conversations.update_conversation(chat.id, None, chat_mode)
    return db, chat.id


def _request(spec: ScheduleSpec, chat: str) -> AgentScheduleRequest:
    return AgentScheduleRequest(spec, chat, chat)


def test_the_cap_and_its_refusal_name_the_number() -> None:
    assert not agent_cap_reached(MAX_AGENT_SCHEDULES - 1)
    assert agent_cap_reached(MAX_AGENT_SCHEDULES)
    assert str(MAX_AGENT_SCHEDULES) in cap_refusal()


def test_the_agent_cap_leaves_room_under_the_owners(tmp_path: Path) -> None:
    """Found by review-524: the agent's cap equalled the owner's 20, so it could fill all of it."""
    assert MAX_AGENT_SCHEDULES == 10 < MAX_ENABLED_SCHEDULES
    db, chat = _setup(tmp_path, "full_auto")
    store = AgentScheduleStore(db)
    for hour in range(10):
        store.create(_request(_spec(hour), chat), _NOW)
    with pytest.raises(TooManyAgentSchedulesError):
        store.create(_request(_spec(11), chat), _NOW)
    assert len(ScheduleStore(db).list(None)) == 10
    # The owner's own schedules still have the room the agent cannot take.
    for hour in range(12, 22):
        ScheduleStore(db).create(_spec(hour), _NOW)
    assert len(ScheduleStore(db).list(None)) == MAX_ENABLED_SCHEDULES


def test_a_schedule_is_marked_as_the_agents_with_its_source_chat(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    created = AgentScheduleStore(db).create(_request(_spec(8), chat), _NOW)
    assert created.created_by == "agent"
    assert created.source_conversation_id == chat
    assert ScheduleStore(db).get(created.id) == created


def test_the_store_refuses_a_full_auto_agent_schedule(tmp_path: Path) -> None:
    """Found by review-524: a Full Auto chat let the agent create a Full Auto schedule."""
    db, chat = _setup(tmp_path, "full_auto")
    store = AgentScheduleStore(db)
    with pytest.raises(FullAutoFromAgentError):
        store.create(_request(_spec(8, "full_auto"), chat), _NOW)
    assert ScheduleStore(db).list(None) == []
    assert store.create(_request(_spec(8), chat), _NOW).approval_mode == "ask_risky"


def test_one_more_active_agent_schedule_than_the_cap_is_refused(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    store = AgentScheduleStore(db)
    for hour in range(MAX_AGENT_SCHEDULES):
        store.create(_request(_spec(hour), chat), _NOW)
    assert store.active_count() == MAX_AGENT_SCHEDULES
    with pytest.raises(TooManyAgentSchedulesError):
        store.create(_request(_spec(23), chat), _NOW)
    assert len(ScheduleStore(db).list(None)) == MAX_AGENT_SCHEDULES


def test_paused_and_fired_schedules_do_not_count_toward_the_cap(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    store = AgentScheduleStore(db)
    paused = store.create(_request(_spec(1), chat), _NOW)
    fired = store.create(_request(_spec(2, kind="once"), chat), _NOW)
    store.create(_request(_spec(3), chat), _NOW)
    ScheduleStore(db).create(_spec(4), _NOW)  # the owner's own
    with closing(connect(db)) as connection, connection:
        connection.execute("UPDATE schedules SET enabled = 0 WHERE id = ?", (paused.id,))
        connection.execute("UPDATE schedules SET last_slot = run_at WHERE id = ?", (fired.id,))
    assert store.active_count() == 1
