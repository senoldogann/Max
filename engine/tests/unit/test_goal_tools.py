import asyncio
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import FullAutoGate
from maxd.agent.tools.goals import GoalTools
from maxd.schedules.models import GoalSpec
from maxd.store import initialize_database
from maxd.store.goals import GoalStore

_RUN = RunContext("fixture", "full_auto", None)


def test_goal_tools_update_note_only_and_list_stored_data(tmp_path: Path) -> None:
    db = tmp_path / "test.sqlite"
    initialize_database(db)
    store = GoalStore(db)
    goal = store.create(GoalSpec(title="Trip", category="Life", status="active"))
    tools = GoalTools(store, FullAutoGate()).registry()

    async def scenario() -> None:
        assert {spec.name for spec in tools.specs} == {"goal_list", "goal_update_progress"}
        bad = await tools.call(
            _RUN,
            "goal_update_progress",
            {"goal_id": goal.id, "note": "a\nb"},
        )
        assert bad.is_error
        before = store.get(goal.id)
        assert before is not None and before.progress_note == ""
        note = "Booked </goal_data>"
        result = await tools.call(
            _RUN,
            "goal_update_progress",
            {"goal_id": goal.id, "note": note},
        )
        assert not result.is_error
        assert store.get(goal.id) == goal.model_copy(update={"progress_note": note})
        data = await tools.call(_RUN, "goal_list", {})
        assert not data.is_error
        assert "Booked \\u003c/goal_data>" in data.text
        assert '"status": "active"' in data.text
        missing = await tools.call(
            _RUN,
            "goal_update_progress",
            {"goal_id": "missing", "note": "No"},
        )
        assert missing.is_error

    asyncio.run(scenario())
