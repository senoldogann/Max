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
from maxd.json_types import JsonValue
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
        # Memory first; the schedule's own System settings category stays (task 326).
        assert card.category == "memory"
        assert card.categories == ("memory", "system_settings")
        # The schedule card is the generic title with the prompt on its own row.
        assert card.title_key == "generic"
        rows = {detail.label: detail.value for detail in card.details}
        assert rows["Schedule"] == prompt
        assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
        assert not (await task).is_error

    asyncio.run(scenario())


def test_the_schedule_card_shows_goal_and_desktop_as_saved(tmp_path: Path) -> None:
    """Astra's PR #312 review: goal_id and needs_desktop were not on the card.

    Changing either field changes the card, a missing goal reads as an
    explicit "no goal", and every card value matches the saved row.
    """

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        tools = _goal_tools(fixture)
        clean = fixture.run("full_auto")
        created = await tools.call(clean, "goal_create", {"title": "Save", "category": "money"})
        assert not created.is_error, created.text
        goal_id = json.loads(created.text.splitlines()[2])["id"]
        variants: list[tuple[str | None, bool]] = [
            (None, False),
            (goal_id, False),
            (goal_id, True),
            (None, True),
        ]
        cards: list[dict[str, str]] = []
        for index, (goal, desktop) in enumerate(variants):
            prompt = f"Variant {index}"
            args = _schedule_args(prompt) | {"needs_desktop": desktop}
            if goal is not None:
                args["goal_id"] = goal
            task = asyncio.create_task(tools.call(_tainted_run(fixture), "schedule_create", args))
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not (pending := fixture.store.list(["pending"], 10)):
                    await asyncio.sleep(0.01)
            [card] = pending
            rows = {detail.label: detail.value for detail in card.details}
            cards.append(rows)
            assert rows["Goal ID"] == (goal if goal is not None else "no goal")
            assert rows["Needs desktop"] == str(desktop).lower()
            assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
            assert not (await task).is_error
            [saved] = [
                row
                for row in ScheduleStore(fixture.settings.database_path).list(None)
                if row.prompt == prompt
            ]
            assert saved.goal_id == goal
            assert saved.needs_desktop is desktop
            assert rows["Goal ID"] == (saved.goal_id or "no goal")
            assert rows["Needs desktop"] == str(saved.needs_desktop).lower()
        # Each field on its own changes the card the owner approves.
        assert cards[0] != cards[1] and cards[1] != cards[2] and cards[0] != cards[3]

    asyncio.run(scenario())


def test_a_schedule_field_that_does_not_fit_the_card_is_refused(tmp_path: Path) -> None:
    """Astra's PR #312 review: the whole displayed tuple is validated.

    A clean prompt does not carry a goal_id the card cannot show whole:
    the write is refused before the gate and no card is created.
    """

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        args = _schedule_args("Clean prompt") | {"goal_id": "goal\u200b1"}
        result = await _goal_tools(fixture).call(_tainted_run(fixture), "schedule_create", args)
        assert result.is_error and "280 characters" in result.text
        assert fixture.store.list(["pending"], 10) == []
        assert ScheduleStore(fixture.settings.database_path).list(None) == []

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


def test_untainted_goal_write_keeps_no_category_and_schedule_its_own(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        # Even a Memory Block does not govern them untainted, and a long
        # prompt is stored as today: the limit is taint-only.
        fixture.set_policy("memory", "block")
        run = fixture.run("full_auto")
        tools = _goal_tools(fixture)
        goal = await tools.call(run, "goal_create", {"title": "Pay\u200bnow", "category": "money"})
        assert not goal.is_error, goal.text
        # A schedule write still asks in every mode (task 326), as System
        # settings, never as Memory: the Memory Block does not refuse it.
        task = asyncio.create_task(tools.call(run, "schedule_create", _schedule_args("P" * 2000)))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not (pending := fixture.store.list(["pending"], 10)):
                await asyncio.sleep(0.01)
        [card] = pending
        assert card.category == "system_settings" and card.categories == ("system_settings",)
        assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
        schedule = await task
        assert not schedule.is_error, schedule.text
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
    return MemoryTools(
        files, fixture.gate, tmp_path / "memory-backups", fixture.settings.database_path
    ).registry()


def test_a_tainted_memory_append_that_does_not_fit_is_refused(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = _tainted_run(fixture)
        tools = _memory_tools(fixture, tmp_path)
        for text in ("x" * 281, "pay\u200bnow", "pay\U000e0041now"):
            result = await tools.call(run, "memory_append", {"text": text})
            assert result.is_error and "280 characters" in result.text, text
        assert fixture.store.list(["pending"], 10) == []
        # Untainted, an append the entry rules accept is stored as today.
        clean = fixture.run("full_auto")
        stored = await tools.call(clean, "memory_append", {"text": "Likes green tea."})
        assert not stored.is_error, stored.text

    asyncio.run(scenario())


def test_a_tainted_memory_edit_change_must_fit_the_card(tmp_path: Path) -> None:
    """Merge of #312 with main's keyed MEMORY.md writes (task 543):
    memory_edit replaced the whole-file MEMORY.md write, and a tainted
    edit whose change the card cannot show whole is refused before the
    gate, like the tainted memory_write it replaced."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = _tainted_run(fixture)
        tools = _memory_tools(fixture, tmp_path)
        ops: list[JsonValue] = [
            {
                "kind": "add",
                "section": "Preferences",
                "key": f"long-{index}",
                "text": f"Fact {index} " + "word " * 40,
                "source": "said",
            }
            for index in range(2)
        ]
        result = await tools.call(run, "memory_edit", {"ops": ops})
        assert result.is_error and "280 characters" in result.text, result.text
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
