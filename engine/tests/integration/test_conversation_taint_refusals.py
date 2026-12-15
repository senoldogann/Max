"""Taint-caused refusals as ``step_refused`` events (merge of #312 with task 387).

Found merging PR #312 with main's typed refusals: the tainted card-fit
refusals (goal, schedule and memory writes whose text the card cannot
show whole) returned a bare ``ToolResult``, so the refusal-recording
wrapper saw no ``StepRefusal`` and recorded nothing. They are refused
before any card exists, so they record as ``unshowable``, named the way
the card would have been. A taint-forced ask is a card, not a refusal:
an owner's Deny on it records no event, the resolved card already says
Denied. A tainted write under a Memory Block records ``blocked_by_policy``.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.refusal_recording import recording_refusals
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.step_refused import StepRefused
from maxd.store.goals import GoalStore, ScheduleStore
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS


def _tainted_run(fixture: PolicyFixture) -> RunContext:
    run = fixture.run("full_auto")
    run.taint.mark()
    return run


def _recorded(registry: ToolRegistry) -> tuple[ToolRegistry, list[StepRefused]]:
    events: list[StepRefused] = []
    return recording_refusals(registry, lambda _run_id, event: events.append(event)), events


def _goal_tools(fixture: PolicyFixture) -> ToolRegistry:
    return GoalTools(
        GoalStore(fixture.settings.database_path),
        fixture.gate,
        ScheduleStore(fixture.settings.database_path),
        provider="claude-subscription",
        owner_zone=lambda: "Europe/Helsinki",
        now=lambda: datetime.now(UTC),
    ).registry()


def _memory_tools(fixture: PolicyFixture, tmp_path: Path) -> ToolRegistry:
    from maxd.agent.tools.memory import MemoryTools
    from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles

    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    return MemoryTools(
        files, fixture.gate, tmp_path / "memory-backups", fixture.settings.database_path
    ).registry()


def _schedule_args(prompt: str) -> JsonObject:
    return {"prompt": prompt, "kind": "cron", "cron": "0 9 * * *", "timezone": "Europe/Helsinki"}


def test_tainted_goal_and_schedule_card_refusals_record_unshowable(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        tools, events = _recorded(_goal_tools(fixture))
        run = _tainted_run(fixture)
        goal = await tools.call(run, "goal_create", {"title": "Tidy\u200bup", "category": "home"})
        schedule = await tools.call(run, "schedule_create", _schedule_args("P" * 281))
        assert goal.is_error and schedule.is_error
        assert [(event.tool, event.refusal.reason) for event in events] == [
            ("goal_create", "unshowable"),
            ("schedule_create", "unshowable"),
        ]
        goal_event, schedule_event = events
        assert goal_event.refusal.categories == ("memory",)
        # A schedule write keeps its own System settings category (task 326).
        assert schedule_event.refusal.categories == ("memory", "system_settings")
        # The goal title is owner or page text: never in the event.
        assert all(event.refusal.title_args.goal == "" for event in events)
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_tainted_memory_card_refusals_record_unshowable(tmp_path: Path) -> None:
    async def scenario() -> None:
        from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles

        fixture = PolicyFixture(tmp_path, 3)
        tools, events = _recorded(_memory_tools(fixture, tmp_path))
        run = _tainted_run(fixture)
        appended = await tools.call(run, "memory_append", {"text": "x" * 281})
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        soul = files.snapshot("soul")
        written = await tools.call(
            run,
            "memory_write",
            {"file": "soul", "revision": soul.revision, "content": soul.data.decode() + "A\tB\n"},
        )
        assert appended.is_error and written.is_error
        assert [
            (event.tool, event.refusal.reason, event.refusal.title_args.file) for event in events
        ] == [
            ("memory_append", "unshowable", "MEMORY.md"),
            ("memory_write", "unshowable", "SOUL.md"),
        ]
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_denied_taint_ask_records_no_step_refused(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("memory", "allow")
        tools, events = _recorded(_goal_tools(fixture))
        task = asyncio.create_task(
            tools.call(_tainted_run(fixture), "goal_create", {"title": "Save", "category": "money"})
        )
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not (pending := fixture.store.list(["pending"], 10)):
                await asyncio.sleep(0.01)
        [card] = pending
        assert fixture.broker.decide(card.id, False, fixture.device_id, None) is not None
        assert (await task).is_error
        assert events == []

    asyncio.run(scenario())


def test_a_memory_block_on_a_tainted_goal_write_records_blocked_by_policy(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("memory", "block")
        tools, events = _recorded(_goal_tools(fixture))
        result = await tools.call(
            _tainted_run(fixture), "goal_create", {"title": "Save", "category": "money"}
        )
        assert result.is_error
        [event] = events
        assert (event.tool, event.refusal.reason) == ("goal_create", "blocked_by_policy")
        assert event.refusal.categories == ("memory",)

    asyncio.run(scenario())
