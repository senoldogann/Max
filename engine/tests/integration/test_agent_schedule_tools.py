"""The agent creates, lists and deletes schedules through the real gate (task 326).

Every create and delete opens a card, in Full Auto too: until conversation
taint lands (task 319) every chat counts as tainted, and a tainted chat
always asks. The card names the prompt, when it runs and its mode.
"""

import asyncio
import json
from collections.abc import Coroutine
from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.agent.tools.schedules import ScheduleTools
from maxd.approvals.types import Approval
from maxd.schedules.models import SchedulePatch, ScheduleSpec
from maxd.store.goals import ScheduleStore
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
_DAILY: JsonObject = {"prompt": "Brief me on the weather", "kind": "cron", "cron": "0 8 * * *"}


def _tools(fixture: PolicyFixture) -> tuple[ScheduleStore, ToolRegistry]:
    schedules = ScheduleStore(fixture.settings.database_path)
    tools = ScheduleTools(
        schedules,
        fixture.gate,
        "claude-subscription",
        owner_zone=lambda: "Europe/Istanbul",
        now=lambda: _NOW,
    ).registry()
    return schedules, tools


async def _pending_card(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    return card


async def _answered(
    fixture: PolicyFixture, call: Coroutine[None, None, ToolResult], allow: bool
) -> tuple[Approval, ToolResult]:
    task = asyncio.create_task(call)
    card = await _pending_card(fixture)
    assert fixture.broker.decide(card.id, allow, fixture.device_id, None) is not None
    return card, await asyncio.wait_for(task, HANG_GUARD_SECONDS)


def _rows(card: Approval) -> dict[str, str]:
    return {detail.label: detail.value for detail in card.details}


def test_create_list_and_delete_each_ask_even_in_full_auto(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        run = fixture.run("full_auto")

        card, created = await _answered(fixture, tools.call(run, "schedule_create", _DAILY), True)
        assert not created.is_error, created.text
        assert card.tool == "schedule_create"
        assert card.category == "system_settings"
        assert card.title_key == "schedule_create"
        assert _rows(card)["Schedule"] == "Brief me on the weather"
        assert "Action" not in _rows(card) and "Goal ID" not in _rows(card)
        assert _rows(card)["When"] == "0 8 * * * · Europe/Istanbul"
        assert _rows(card)["Risky actions"] == "ask_risky"
        [stored] = schedules.list(None)
        assert stored.enabled
        assert stored.created_by == "agent"
        assert stored.source_conversation_id == run.conversation_id

        # A read never asks.
        listed = await asyncio.wait_for(tools.call(run, "schedule_list", {}), HANG_GUARD_SECONDS)
        payload = json.loads(listed.text.split("\n", 1)[1].rsplit("\n", 1)[0])
        assert [row["id"] for row in payload] == [stored.id]
        assert payload[0]["created_by"] == "agent"

        card, deleted = await _answered(
            fixture, tools.call(run, "schedule_delete", {"schedule_id": stored.id}), True
        )
        assert not deleted.is_error, deleted.text
        assert card.category == "delete"
        assert card.title_key == "schedule_delete"
        assert _rows(card)["Schedule"] == "Brief me on the weather"
        assert "Action" not in _rows(card)
        assert schedules.list(None) == []

    asyncio.run(scenario())


def test_a_denied_card_creates_and_deletes_nothing(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        run = fixture.run("full_auto")
        _card, refused = await _answered(fixture, tools.call(run, "schedule_create", _DAILY), False)
        assert refused.is_error
        assert schedules.list(None) == []

        owners = schedules.create(
            ScheduleSpec(prompt="Owner's", kind="cron", cron="0 9 * * 1", timezone="UTC"), _NOW
        )
        # A denied card ends asking in that run, so the delete runs in another.
        other = fixture.run("full_auto")
        _card, kept = await _answered(
            fixture, tools.call(other, "schedule_delete", {"schedule_id": owners.id}), False
        )
        assert kept.is_error
        assert schedules.get(owners.id) == owners

    asyncio.run(scenario())


def test_a_block_refuses_without_a_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        fixture.set_policy("system_settings", "block")
        run = fixture.run("full_auto")
        refused = await asyncio.wait_for(
            tools.call(run, "schedule_create", _DAILY), HANG_GUARD_SECONDS
        )
        assert refused.is_error
        assert "Blocked by permissions: system_settings" in refused.text
        assert fixture.store.list(["pending", "denied", "allowed"], 10) == []
        assert schedules.list(None) == []

    asyncio.run(scenario())


def test_a_blocked_schedule_step_carries_its_typed_refusal(tmp_path: Path) -> None:
    """Found merging PR 524 with main's gate split (task 387): the schedule
    tools answered a refusal as plain text, so a Block on schedule_create or
    schedule_delete recorded no ``step_refused`` event, unlike every other
    gated tool."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        fixture.set_policy("system_settings", "block")
        fixture.set_policy("delete", "block")
        run = fixture.run("full_auto")
        created = await asyncio.wait_for(
            tools.call(run, "schedule_create", _DAILY), HANG_GUARD_SECONDS
        )
        assert created.refusal is not None
        assert created.refusal.reason == "blocked_by_policy"
        assert created.refusal.title_key == "schedule_create"
        assert "system_settings" in created.refusal.categories

        owners = schedules.create(
            ScheduleSpec(prompt="Owner's", kind="cron", cron="0 9 * * 1", timezone="UTC"), _NOW
        )
        deleted = await asyncio.wait_for(
            tools.call(run, "schedule_delete", {"schedule_id": owners.id}), HANG_GUARD_SECONDS
        )
        assert deleted.refusal is not None
        assert deleted.refusal.reason == "blocked_by_policy"
        assert deleted.refusal.title_key == "schedule_delete"
        assert "delete" in deleted.refusal.categories
        assert schedules.get(owners.id) == owners

    asyncio.run(scenario())


async def _refused_without_card(
    fixture: PolicyFixture, call: Coroutine[None, None, ToolResult]
) -> ToolResult:
    """The call's result when it ends before any card opens; a card fails the test."""
    task = asyncio.create_task(call)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not task.done():
            if pending := fixture.store.list(["pending"], 10):
                fixture.broker.decide(pending[0].id, False, fixture.device_id, None)
                await task
                raise AssertionError("a card opened for a call that must be refused first")
            await asyncio.sleep(0.01)
    return task.result()


def _long_prompt(length: int) -> str:
    return ("Check the mail " * length)[: length - 1] + "."


def test_the_card_shows_the_whole_prompt_across_rows(tmp_path: Path) -> None:
    """Found by review-524: the card cut the prompt at 100 characters with no sign of it."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        prompt = _long_prompt(2000)
        assert len(prompt) == 2000
        call = tools.call(fixture.run("ask_risky"), "schedule_create", {**_DAILY, "prompt": prompt})
        card, created = await _answered(fixture, call, True)
        assert not created.is_error, created.text
        shown = [row for row in card.details if row.label.startswith("Schedule")]
        assert len(shown) > 1
        assert "".join(row.value for row in shown) == prompt
        [stored] = schedules.list(None)
        assert stored.prompt == prompt

    asyncio.run(scenario())


def test_an_agent_prompt_over_2000_characters_is_refused(tmp_path: Path) -> None:
    """Found by review-524: the agent could create an 8192-character prompt the card hid."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        arguments: JsonObject = {**_DAILY, "prompt": _long_prompt(2001)}
        result = await _refused_without_card(
            fixture, tools.call(fixture.run("ask_risky"), "schedule_create", arguments)
        )
        assert result.is_error
        assert "2000" in result.text and "2001" in result.text
        assert schedules.list(None) == []

    asyncio.run(scenario())


def test_full_auto_from_the_agent_is_refused_even_in_a_full_auto_chat(tmp_path: Path) -> None:
    """Found by review-524: only the owner's own route, with device proof, sets Full Auto."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        arguments: JsonObject = {**_DAILY, "approval_mode": "full_auto"}
        result = await _refused_without_card(
            fixture, tools.call(fixture.run("full_auto"), "schedule_create", arguments)
        )
        assert result.is_error
        assert "ask_risky" in result.text and "owner" in result.text
        assert schedules.list(None) == []

    asyncio.run(scenario())


def test_an_owner_edit_while_the_delete_card_waits_keeps_the_schedule(tmp_path: Path) -> None:
    """The delete removed by id alone, so an edit made while the card waited was lost.

    Found by dot's audit of main d7a237a5 (task 768).
    """

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        owners = schedules.create(
            ScheduleSpec(prompt="Owner's", kind="cron", cron="0 9 * * 1", timezone="UTC"), _NOW
        )
        run = fixture.run("full_auto")
        task = asyncio.create_task(tools.call(run, "schedule_delete", {"schedule_id": owners.id}))
        card = await _pending_card(fixture)
        assert _rows(card)["Schedule"] == "Owner's"
        edited = schedules.patch(owners.id, SchedulePatch(prompt="Owner's, rewritten"), _NOW)
        assert edited is not None
        assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
        result = await asyncio.wait_for(task, HANG_GUARD_SECONDS)

        assert result.is_error
        assert "changed" in result.text
        assert schedules.get(owners.id) == edited

    asyncio.run(scenario())


def test_a_run_finishing_while_the_delete_card_waits_still_deletes(tmp_path: Path) -> None:
    """Only owner-editable fields count as a new revision, not run bookkeeping (task 768)."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        schedules, tools = _tools(fixture)
        owners = schedules.create(
            ScheduleSpec(prompt="Owner's", kind="cron", cron="0 9 * * 1", timezone="UTC"), _NOW
        )
        task = asyncio.create_task(
            tools.call(fixture.run("full_auto"), "schedule_delete", {"schedule_id": owners.id})
        )
        card = await _pending_card(fixture)
        assert schedules.record_failure(owners.id) == 1
        assert fixture.broker.decide(card.id, True, fixture.device_id, None) is not None
        result = await asyncio.wait_for(task, HANG_GUARD_SECONDS)

        assert not result.is_error, result.text
        assert schedules.get(owners.id) is None

    asyncio.run(scenario())
