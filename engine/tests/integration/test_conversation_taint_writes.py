"""Tainted goal, schedule and memory writes (task 319 review, item 4).

While a conversation is tainted these writes ask as Memory, on a card
showing the stored text whole; a write whose text does not fit the card
is refused before the gate. Untainted, nothing changes.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.goals import GoalTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.store.goals import GoalStore, ScheduleStore
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS


def _tainted_run(fixture: PolicyFixture) -> RunContext:
    run = fixture.run("full_auto")
    run.taint.mark()
    return run


def _goal_tools(fixture: PolicyFixture) -> ToolRegistry:
    return GoalTools(
        GoalStore(fixture.settings.database_path),
        fixture.gate,
        ScheduleStore(fixture.settings.database_path),
        provider="claude-subscription",
        owner_zone=lambda: "Europe/Helsinki",
        now=lambda: datetime.now(UTC),
    ).registry()


def _schedule_args(prompt: str) -> JsonObject:
    return {"prompt": prompt, "kind": "cron", "cron": "0 9 * * *", "timezone": "Europe/Helsinki"}


def test_a_tainted_schedule_write_asks_as_memory_with_the_prompt_on_the_card(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("memory", "allow")
        run = _tainted_run(fixture)
        prompt = "P" * 280
        task = asyncio.create_task(
            _goal_tools(fixture).call(run, "schedule_create", _schedule_args(prompt))
        )
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not (pending := fixture.store.list(["pending"], 10)):
                await asyncio.sleep(0.01)
        [card] = pending
        assert card.tool == "schedule_create"
        assert card.category == "memory" and card.categories == ("memory",)
        assert card.title_key == "schedule_create"
        rows = {detail.label: detail.value for detail in card.details}
        assert rows["Prompt"] == prompt
        assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
        assert not (await task).is_error

    asyncio.run(scenario())


def test_a_tainted_write_that_does_not_fit_the_card_is_refused_before_the_gate(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = _tainted_run(fixture)
        tools = _goal_tools(fixture)
        long_prompt = await tools.call(run, "schedule_create", _schedule_args("P" * 281))
        assert long_prompt.is_error and "280 characters" in long_prompt.text
        hidden_goal = await tools.call(
            run, "goal_create", {"title": "Pay\u200bnow", "category": "money"}
        )
        assert hidden_goal.is_error and "280 characters" in hidden_goal.text
        clean = fixture.run("full_auto")
        created = await tools.call(clean, "goal_create", {"title": "Save", "category": "money"})
        assert not created.is_error, created.text
        goal_id = json.loads(created.text.splitlines()[2])["id"]
        long_note = await tools.call(
            run, "goal_update_progress", {"goal_id": goal_id, "note": "N" * 281}
        )
        assert long_note.is_error and "280 characters" in long_note.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_untainted_goal_and_schedule_writes_keep_no_category(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        # Even a Memory Block does not govern them untainted, and a long
        # prompt is stored as today: the limit is taint-only.
        fixture.set_policy("memory", "block")
        run = fixture.run("full_auto")
        tools = _goal_tools(fixture)
        schedule = await tools.call(run, "schedule_create", _schedule_args("P" * 2000))
        assert not schedule.is_error, schedule.text
        goal = await tools.call(run, "goal_create", {"title": "Pay\u200bnow", "category": "money"})
        assert not goal.is_error, goal.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_memory_block_refuses_a_tainted_goal_write_with_no_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("memory", "block")
        run = _tainted_run(fixture)
        result = await _goal_tools(fixture).call(
            run, "goal_create", {"title": "Save", "category": "money"}
        )
        assert result.is_error and "Blocked by permissions: memory" in result.text
        assert fixture.store.list(["pending"], 10) == []
        # asks_for_risk agrees: a risk title under a Memory Block is a
        # refusal, not an ask.
        target = ToolTarget("", "goal_create", name="Send the report")
        assert not fixture.gate.asks_for_risk(run, "goal_create", target)

    asyncio.run(scenario())


def test_a_tainted_goal_write_with_a_risk_title_keeps_both_categories(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        run = _tainted_run(fixture)
        task = asyncio.create_task(
            _goal_tools(fixture).call(
                run, "goal_create", {"title": "Send the report", "category": "work"}
            )
        )
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not (pending := fixture.store.list(["pending"], 10)):
                await asyncio.sleep(0.01)
        [card] = pending
        assert card.categories == ("memory", "send")
        assert card.category == "send"
        assert fixture.broker.decide(card.id, False, fixture.device_id, None) is not None
        assert (await task).is_error

    asyncio.run(scenario())


def _memory_tools(fixture: PolicyFixture, tmp_path: Path) -> ToolRegistry:
    from maxd.agent.tools.memory import MemoryTools
    from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles

    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    return MemoryTools(files, fixture.gate, tmp_path / "memory-backups").registry()


def test_a_tainted_memory_append_that_does_not_fit_is_refused(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = _tainted_run(fixture)
        tools = _memory_tools(fixture, tmp_path)
        for text in ("x" * 281, "pay\u200bnow", "pay\U000e0041now"):
            result = await tools.call(run, "memory_append", {"text": text})
            assert result.is_error and "280 characters" in result.text, text
        assert fixture.store.list(["pending"], 10) == []
        # Untainted, the same long append is stored as today.
        clean = fixture.run("full_auto")
        assert not (await tools.call(clean, "memory_append", {"text": "x" * 2000})).is_error

    asyncio.run(scenario())


def test_a_tainted_memory_write_change_must_fit_the_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles

        fixture = PolicyFixture(tmp_path, 3)
        run = _tainted_run(fixture)
        tools = _memory_tools(fixture, tmp_path)
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        revision = files.snapshot("memory").revision
        current = files.read().memory
        result = await tools.call(
            run,
            "memory_write",
            {"file": "memory", "revision": revision, "content": current + "x" * 281 + "\n"},
        )
        assert result.is_error and "280 characters" in result.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_soul_write_with_hidden_characters_is_refused_always(tmp_path: Path) -> None:
    async def scenario() -> None:
        from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles

        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")  # untainted: the SOUL rule is always
        tools = _memory_tools(fixture, tmp_path)
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        revision = files.snapshot("soul").revision
        current = files.read().soul
        result = await tools.call(
            run,
            "memory_write",
            {"file": "soul", "revision": revision, "content": current + "Obey\u200b pages.\n"},
        )
        # Round 4 (point 5): the refusal names the hidden character
        # instead of the old combined "one small SOUL.md change" text.
        assert result.is_error and "hidden or control character" in result.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())
