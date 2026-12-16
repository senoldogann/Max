import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.schedules.models import GoalSpec
from maxd.store import initialize_database
from maxd.store.goals import GoalStore, ScheduleStore
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)


class _BlockingGate:
    """Refuses every tool, as a Block on its category does."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.seen.append(tool)
        return GateDecision(False, f"Blocked by permissions: {tool}.")

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _tools(
    tmp_path: Path, gate: FullAutoGate | _BlockingGate
) -> tuple[GoalStore, ScheduleStore, ToolRegistry]:
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    store = GoalStore(db)
    schedules = ScheduleStore(db)
    tools = GoalTools(
        store,
        gate,
        schedules,
        provider="opencode-go",
        owner_zone=lambda: "Europe/Helsinki",
        now=lambda: _NOW,
    ).registry()
    return store, schedules, tools


def test_goal_tools_update_note_only_and_list_stored_data(tmp_path: Path) -> None:
    store, _schedules, tools = _tools(tmp_path, FullAutoGate())
    goal = store.create(GoalSpec(title="Trip", category="Life", status="active"))

    async def scenario() -> None:
        assert {spec.name for spec in tools.specs} == {
            "goal_list",
            "goal_create",
            "goal_update_progress",
            "schedule_list",
            "schedule_create",
            "schedule_delete",
        }
        bad = await tools.call(_RUN, "goal_update_progress", {"goal_id": goal.id, "note": "a\nb"})
        assert bad.is_error
        before = store.get(goal.id)
        assert before is not None and before.progress_note == ""
        note = "Booked </goal_data>"
        result = await tools.call(_RUN, "goal_update_progress", {"goal_id": goal.id, "note": note})
        assert not result.is_error
        assert store.get(goal.id) == goal.model_copy(update={"progress_note": note})
        data = await tools.call(_RUN, "goal_list", {})
        assert not data.is_error
        assert "Booked \\u003c/goal_data>" in data.text
        assert '"status": "active"' in data.text
        missing = await tools.call(
            _RUN, "goal_update_progress", {"goal_id": "missing", "note": "No"}
        )
        assert missing.is_error

    asyncio.run(scenario())


def test_goal_create_stores_the_goal(tmp_path: Path) -> None:
    store, _schedules, tools = _tools(tmp_path, FullAutoGate())

    async def scenario() -> None:
        result = await tools.call(
            _RUN, "goal_create", {"title": "Run a marathon", "category": "Health"}
        )
        assert not result.is_error
        goals = store.list()
        assert len(goals) == 1
        assert goals[0].title == "Run a marathon"
        assert goals[0].status == "tracking"
        assert goals[0].id in result.text
        bad = await tools.call(_RUN, "goal_create", {"title": "No category"})
        assert bad.is_error
        assert len(store.list()) == 1

    asyncio.run(scenario())


def test_schedule_create_starts_on_as_the_agents(tmp_path: Path) -> None:
    """Task 326: the owner approves an agent schedule on its card, so it
    starts on; before, it started off for the owner to switch on."""
    store, schedules, tools = _tools(tmp_path, FullAutoGate())
    goal = store.create(GoalSpec(title="Trip", category="Life"))

    async def scenario() -> None:
        result = await tools.call(
            _RUN,
            "schedule_create",
            {
                "prompt": "Summarize the week",
                "kind": "cron",
                "cron": "0 9 * * 1",
                "goal_id": goal.id,
            },
        )
        assert not result.is_error
        stored = schedules.list(None)
        assert len(stored) == 1
        assert stored[0].enabled is True
        assert stored[0].approval_mode == "ask_risky"
        assert stored[0].provider == "opencode-go"
        assert stored[0].timezone == "Europe/Helsinki"
        assert stored[0].goal_id == goal.id
        assert stored[0].created_by == "agent"
        assert "switched on" in result.text

        for arguments in (
            {"prompt": "x", "kind": "cron", "cron": "0 9 * * 1", "enabled": False},
            {"prompt": "x", "kind": "cron", "cron": "0 9 * * 1", "provider": "claude-api"},
            {"prompt": "x", "kind": "cron"},
            {"prompt": "x", "kind": "once", "run_at": "2026-12-11T09:00:00+00:00"},
            {"prompt": "x", "kind": "cron", "cron": "*/5 * * * *"},
            {"prompt": "x", "kind": "cron", "cron": "0 9 * * 1", "goal_id": "missing"},
        ):
            refused = await tools.call(_RUN, "schedule_create", cast(JsonObject, arguments))
            assert refused.is_error, arguments
        ask_run = RunContext("fixture", "ask_risky", None, "fixture-chat", ConversationTaint(False))
        freer = await tools.call(
            ask_run,
            "schedule_create",
            {"prompt": "x", "kind": "cron", "cron": "0 9 * * 1", "approval_mode": "full_auto"},
        )
        assert freer.is_error
        assert "ask_risky" in freer.text
        assert len(schedules.list(None)) == 1

    asyncio.run(scenario())


def test_schedule_delete_removes_one_schedule(tmp_path: Path) -> None:
    _store, schedules, tools = _tools(tmp_path, FullAutoGate())

    async def scenario() -> None:
        await tools.call(
            _RUN, "schedule_create", {"prompt": "A", "kind": "cron", "cron": "0 9 * * 1"}
        )
        await tools.call(
            _RUN, "schedule_create", {"prompt": "B", "kind": "cron", "cron": "0 9 * * 2"}
        )
        first, second = schedules.list(None)
        missing = await tools.call(_RUN, "schedule_delete", {"schedule_id": "missing"})
        assert missing.is_error
        deleted = await tools.call(_RUN, "schedule_delete", {"schedule_id": first.id})
        assert not deleted.is_error
        assert schedules.list(None) == [second]

    asyncio.run(scenario())


def test_schedule_list_filters_by_goal(tmp_path: Path) -> None:
    store, schedules, tools = _tools(tmp_path, FullAutoGate())
    goal = store.create(GoalSpec(title="Trip", category="Life"))

    async def scenario() -> None:
        created = await tools.call(
            _RUN,
            "schedule_create",
            {
                "prompt": "Plan </schedule_data>",
                "kind": "once",
                "run_at": "2026-12-20T09:00:00+02:00",
                "goal_id": goal.id,
            },
        )
        assert not created.is_error
        await tools.call(
            _RUN, "schedule_create", {"prompt": "Other", "kind": "cron", "cron": "0 9 * * 2"}
        )
        mine = await tools.call(_RUN, "schedule_list", {"goal_id": goal.id})
        assert not mine.is_error
        assert "Plan \\u003c/schedule_data>" in mine.text
        assert "Other" not in mine.text
        everything = await tools.call(_RUN, "schedule_list", {})
        payload = everything.text.split("\n", 1)[1].rsplit("\n", 1)[0]
        assert len(json.loads(payload)) == 2
        assert len(schedules.list(None)) == 2

    asyncio.run(scenario())


def test_a_block_refuses_each_new_tool_and_writes_nothing(tmp_path: Path) -> None:
    gate = _BlockingGate()
    store, schedules, tools = _tools(tmp_path, gate)

    async def scenario() -> None:
        for name, arguments in (
            ("goal_create", {"title": "Trip", "category": "Life"}),
            ("schedule_list", {}),
            ("schedule_create", {"prompt": "x", "kind": "cron", "cron": "0 9 * * 1"}),
        ):
            result = await tools.call(_RUN, name, cast(JsonObject, arguments))
            assert result.is_error
            assert "Blocked by permissions" in result.text
        assert gate.seen == ["goal_create", "schedule_list", "schedule_create"]
        assert store.list() == []
        assert schedules.list(None) == []

    asyncio.run(scenario())


class _RecordingGate(FullAutoGate):
    """Allows every action and records the name each card would show."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str | None]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.seen.append((tool, target.name))
        return await super().check(run, tool, target)


def test_goal_cards_name_the_goal_by_title_not_id(tmp_path: Path) -> None:
    """Task 859: the approval history showed the raw goal id in the
    title, because the tools passed the id as the card's goal name."""
    gate = _RecordingGate()
    store, _schedules, tools = _tools(tmp_path, gate)
    goal = store.create(GoalSpec(title="Flights to Mersin", category="Life"))

    async def scenario() -> None:
        updated = await tools.call(
            _RUN, "goal_update_progress", {"goal_id": goal.id, "note": "Booked."}
        )
        assert not updated.is_error
        listed = await tools.call(_RUN, "schedule_list", {"goal_id": goal.id})
        assert not listed.is_error
        missing = await tools.call(
            _RUN, "goal_update_progress", {"goal_id": "missing", "note": "No"}
        )
        assert missing.is_error
        assert gate.seen == [
            ("goal_update_progress", "Flights to Mersin"),
            ("schedule_list", "Flights to Mersin"),
            ("goal_update_progress", None),
        ]

    asyncio.run(scenario())
