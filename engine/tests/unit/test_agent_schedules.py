"""The agent's own schedules: the cap and the approval-mode ceiling (task 326)."""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.schedules.agent_rules import (
    agent_cap_reached,
    cap_refusal,
    mode_ceiling,
    within_ceiling,
)
from maxd.schedules.models import ApprovalMode, ScheduleKind, ScheduleSpec
from maxd.schedules.rules import MAX_AGENT_SCHEDULES
from maxd.store import ConversationStore, initialize_database
from maxd.store.agent_schedules import (
    AgentScheduleRequest,
    AgentScheduleStore,
    ModeAboveCeilingError,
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


def _request(spec: ScheduleSpec, chat: str, run_mode: ApprovalMode) -> AgentScheduleRequest:
    return AgentScheduleRequest(spec, run_mode, chat, chat)


def test_the_ceiling_is_the_least_free_mode() -> None:
    assert mode_ceiling(("full_auto", "full_auto")) == "full_auto"
    assert mode_ceiling(("full_auto", "ask_risky")) == "ask_risky"
    assert mode_ceiling(()) == "ask_risky"
    assert within_ceiling("ask_risky", "full_auto")
    assert within_ceiling("full_auto", "full_auto")
    assert not within_ceiling("full_auto", "ask_risky")


def test_the_cap_and_its_refusal_name_the_number() -> None:
    assert MAX_AGENT_SCHEDULES == 20
    assert not agent_cap_reached(MAX_AGENT_SCHEDULES - 1)
    assert agent_cap_reached(MAX_AGENT_SCHEDULES)
    assert str(MAX_AGENT_SCHEDULES) in cap_refusal()


def test_a_schedule_is_marked_as_the_agents_with_its_source_chat(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    created = AgentScheduleStore(db).create(_request(_spec(8), chat, "full_auto"), _NOW)
    assert created.created_by == "agent"
    assert created.source_conversation_id == chat
    assert ScheduleStore(db).get(created.id) == created


def test_the_mode_can_never_be_freer_than_the_conversations(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "ask_risky")
    store = AgentScheduleStore(db)
    # The run started in Full Auto, but the owner has since lowered the chat.
    with pytest.raises(ModeAboveCeilingError) as refused:
        store.create(_request(_spec(8, "full_auto"), chat, "full_auto"), _NOW)
    assert refused.value.ceiling == "ask_risky"
    with pytest.raises(ModeAboveCeilingError):
        store.create(_request(_spec(8, "full_auto"), chat, "ask_risky"), _NOW)
    assert ScheduleStore(db).list(None) == []
    assert store.create(_request(_spec(8), chat, "full_auto"), _NOW).approval_mode == "ask_risky"


def test_full_auto_is_allowed_when_the_run_and_chat_are_full_auto(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    created = AgentScheduleStore(db).create(
        _request(_spec(8, "full_auto"), chat, "full_auto"), _NOW
    )
    assert created.approval_mode == "full_auto"


def test_the_twenty_first_active_agent_schedule_is_refused(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    store = AgentScheduleStore(db)
    for hour in range(MAX_AGENT_SCHEDULES):
        store.create(_request(_spec(hour), chat, "full_auto"), _NOW)
    assert store.active_count() == MAX_AGENT_SCHEDULES
    with pytest.raises(TooManyAgentSchedulesError):
        store.create(_request(_spec(21), chat, "full_auto"), _NOW)
    assert len(ScheduleStore(db).list(None)) == MAX_AGENT_SCHEDULES


def test_paused_and_fired_schedules_do_not_count_toward_the_cap(tmp_path: Path) -> None:
    db, chat = _setup(tmp_path, "full_auto")
    store = AgentScheduleStore(db)
    paused = store.create(_request(_spec(1), chat, "full_auto"), _NOW)
    fired = store.create(_request(_spec(2, kind="once"), chat, "full_auto"), _NOW)
    store.create(_request(_spec(3), chat, "full_auto"), _NOW)
    ScheduleStore(db).create(_spec(4), _NOW)  # the owner's own
    with closing(connect(db)) as connection, connection:
        connection.execute("UPDATE schedules SET enabled = 0 WHERE id = ?", (paused.id,))
        connection.execute("UPDATE schedules SET last_slot = run_at WHERE id = ?", (fired.id,))
    assert store.active_count() == 1
