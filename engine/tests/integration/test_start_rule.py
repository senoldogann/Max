"""A run in progress takes the stricter of its start rule and the current
one (task 386, from the independent design review of task 367).

docs/permissions.md is the contract: the decision for an in-flight run
can narrow but not broaden, for every category and for the mode. A
loosening is written straight to the policy row here, standing in for
the proved PATCH (the proof path has its own tests); the gate, broker
and policy store are the real ones.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.gate import ToolTarget
from maxd.api.run_launch import RunToolAccess
from maxd.browser.driver.act import run_steps
from maxd.browser.driver.types import ElementRef, Step
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.policy import CategoryId, Choice, PolicyCorruptError
from maxd.store.run_queue import MessageRun, enqueue
from support.policy_fixture import PolicyFixture

_SEND = ToolTarget("https://mail.example/", "click", "button", "Send reply")
_MEMORY = ToolTarget("", "write", name="memory")
_GOAL = ToolTarget("", "goal_create", name="Quarterly plan")
_CHANGED = (
    "Permissions changed while this was running. Steps already done stay done; "
    "nothing further was done. To go on, call the tool again with only the steps "
    "not yet taken; that call will ask the owner."
)


def _loosen(fixture: PolicyFixture, category: CategoryId, choice: Choice) -> None:
    """A proved loosening, written as the PATCH would commit it."""
    with sqlite3.connect(fixture.settings.database_path) as db:
        db.execute(
            f'UPDATE permission_policy SET "{category}" = ?, revision = revision + 1 WHERE id = 1',
            (choice,),
        )


def _conversation_of(fixture: PolicyFixture, run_id: str) -> str:
    with sqlite3.connect(fixture.settings.database_path) as db:
        row = db.execute("SELECT conversation_id FROM runs WHERE id = ?", (run_id,)).fetchone()
    assert row is not None
    return str(row[0])


def test_block_loosened_mid_run_still_refuses_this_run(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("memory", "block")
        run = fixture.run("full_auto")
        _loosen(fixture, "memory", "allow")
        refused = await fixture.gate.check(run, "memory_write", _MEMORY)
        assert not refused.allowed
        assert "Blocked by permissions: memory" in refused.reason
        # A run that starts after the loosening is allowed.
        assert (await fixture.gate.check(fixture.run("full_auto"), "memory_write", _MEMORY)).allowed

    asyncio.run(scenario())


def test_ask_loosened_mid_run_still_asks(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("send", "ask")
        run = fixture.run("full_auto")
        _loosen(fixture, "send", "allow")
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        decision = await task
        assert decision.allowed
        # The approved step's live check does not refuse it for asking.
        assert decision.live is not None and decision.live() is None

    asyncio.run(scenario())


def test_allow_tightened_to_ask_mid_batch_refuses_remaining_steps(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        assert decision.live() is None
        fixture.set_policy("send", "ask")
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "permissions_changed"
        assert refusal.reason == _CHANGED
        # The next call opens a card instead of running.
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await task).allowed

    asyncio.run(scenario())


def test_mode_narrowed_mid_run_asks_for_risky_steps(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        with sqlite3.connect(fixture.settings.database_path) as db:
            db.execute(
                "UPDATE conversations SET approval_mode = 'ask_risky' WHERE id = ?",
                (_conversation_of(fixture, run.run_id),),
            )
        refusal = decision.live()
        assert refusal is not None and refusal.kind == "permissions_changed"
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        assert (await task).allowed

    asyncio.run(scenario())


def test_mode_loosened_mid_run_does_not_broaden(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("ask_risky")
        with sqlite3.connect(fixture.settings.database_path) as db:
            db.execute(
                "UPDATE conversations SET approval_mode = 'full_auto' WHERE id = ?",
                (_conversation_of(fixture, run.run_id),),
            )
        task = asyncio.create_task(fixture.gate.check(run, "browser_act", _SEND))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "send"
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await task).allowed

    asyncio.run(scenario())


def test_block_during_dispatch_gives_the_block_reason(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        fixture.set_policy("send", "block")
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "blocked"
        assert refusal.category == "send"
        assert "Blocked by permissions: send" in refusal.reason
        assert "This run has ended" not in refusal.reason
        assert decision.refusal("fallback") == refusal.reason
        # Narrowing also applies at once to the next check.
        refused = await fixture.gate.check(run, "browser_act", _SEND)
        assert not refused.allowed and "Blocked by permissions: send" in refused.reason

    asyncio.run(scenario())


def test_run_without_a_start_rule_refuses_categorized_tools(tmp_path: Path) -> None:
    """Task 386 review: the old test passed even without the explicit
    refusal, because a missing start rule also blocks through the
    per-category comparison. Pin the reason, on the check and on a
    live re-check, and that it never asks for risk."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = replace(fixture.run("full_auto"), start_rule=None)
        refused = await fixture.gate.check(run, "memory_write", _MEMORY)
        assert not refused.allowed
        assert "without a permission start rule" in refused.reason
        assert not fixture.gate.asks_for_risk(run, "browser_act", _SEND)
        # An uncategorized decision is allowed, but its live re-check
        # refuses with the same reason once taint makes it categorized.
        decision = await fixture.gate.check(run, "goal_create", _GOAL)
        assert decision.allowed and decision.live is not None
        run.taint.mark()
        refusal = decision.live()
        assert refusal is not None
        assert "without a permission start rule" in refusal.reason

    asyncio.run(scenario())


def test_web_search_blocked_at_claim_stays_off_after_a_loosening(tmp_path: Path) -> None:
    """Task 386 review: the provider search widened between claim and
    lease when Web browsing was loosened in that window."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "block")
        run = fixture.run("full_auto")
        _loosen(fixture, "web_browsing", "allow")
        access = RunToolAccess("http://127.0.0.1:8770/mcp", RunTokens(), True, fixture.policy)
        with access.lease(run) as connection:
            assert connection.web_search is False
        # A run claimed after the loosening gets the search.
        with access.lease(fixture.run("full_auto")) as connection:
            assert connection.web_search is True

    asyncio.run(scenario())


def test_schedule_run_takes_the_stricter_of_schedule_and_chat_modes(
    tmp_path: Path,
) -> None:
    """Task 386 review: a scheduled run read only the schedule's mode,
    so narrowing its chat mid-run did not narrow the run."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        due = datetime(2026, 12, 12, 18, 5, tzinfo=UTC)
        schedule = ScheduleStore(fixture.settings.database_path).create(
            ScheduleSpec(
                prompt="Check the inbox", kind="once", run_at=due, approval_mode="full_auto"
            ),
            datetime(2026, 12, 12, 18, 0, tzinfo=UTC),
        )
        record = enqueue(
            fixture.settings.database_path,
            MessageRun(
                None,
                schedule.prompt,
                schedule.provider,
                schedule.approval_mode,
                DueSlot(schedule, due),
            ),
        )
        assert record is not None and record.schedule_id == schedule.id
        # A scheduled run queues in its home chat (task 566); claiming
        # it binds its mode and start rule and starts it.
        record = claim_next_chat_message(fixture.settings.database_path, record.conversation_id)
        assert record is not None and record.schedule_id == schedule.id
        run = RunContext(
            record.id,
            "full_auto",
            schedule.id,
            record.conversation_id,
            ConversationTaint(False),
            start_rule=record.start_rule,
        )
        fixture.tokens.mint(run)
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        assert decision.live() is None
        with sqlite3.connect(fixture.settings.database_path) as db:
            db.execute(
                "UPDATE conversations SET approval_mode = 'ask_risky' WHERE id = ?",
                (record.conversation_id,),
            )
        assert fixture.policy.current_mode(run.run_id, schedule.id) == "ask_risky"
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "permissions_changed"
        assert refusal.reason == _CHANGED

    asyncio.run(scenario())


def test_current_mode_unreadable_fails_closed(tmp_path: Path) -> None:
    """Task 386 review: ``current_mode`` let a raw sqlite error escape
    where a policy read raises ``PolicyCorruptError``, so a live
    re-check crashed instead of refusing."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        with sqlite3.connect(fixture.settings.database_path) as db:
            db.execute("DROP TABLE conversations")
        with pytest.raises(PolicyCorruptError):
            fixture.policy.current_mode(run.run_id, None)
        refusal = decision.live()
        assert refusal is not None and refusal.kind == "policy_unreadable"

    asyncio.run(scenario())


def test_unreadable_policy_at_claim_binds_block_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 386 review: binding the all-Block start rule on an
    unreadable policy was silent, on both claim paths."""
    fixture = PolicyFixture(tmp_path, 3)
    with sqlite3.connect(fixture.settings.database_path) as db:
        db.execute("DELETE FROM permission_policy WHERE id = 1")
    with caplog.at_level(logging.WARNING):
        run = fixture.run("full_auto")
        conversation = ConversationStore(fixture.settings.database_path).create_conversation(
            "claim path"
        )
        accepted = accept_chat_message(
            fixture.settings.database_path,
            conversation.id,
            "hi",
            "claude-subscription",
            None,
            (),
        )
        claimed = claim_next_chat_message(fixture.settings.database_path, conversation.id)
    assert run.start_rule is not None
    assert all(result == "block" for _, result in run.start_rule)
    assert claimed is not None and claimed.id == accepted
    assert claimed.start_rule is not None
    assert all(result == "block" for _, result in claimed.start_rule)
    records = [r for r in caplog.records if r.msg == "start_rule_policy_unreadable"]
    assert len(records) == 2
    assert all(r.levelno == logging.WARNING for r in records)
    assert getattr(records[0], "conversation_id", None)
    assert getattr(records[1], "run_id", None) == claimed.id
    assert getattr(records[1], "conversation_id", None) == conversation.id


def test_missing_current_mode_logs_and_keeps_the_start_mode(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 386 review: ``current_mode`` returning ``None`` fell back
    to the start mode silently."""
    fixture = PolicyFixture(tmp_path, 3)
    run = fixture.run("full_auto")
    with sqlite3.connect(fixture.settings.database_path) as db:
        db.execute("DELETE FROM runs WHERE id = ?", (run.run_id,))
    with caplog.at_level(logging.WARNING, logger="maxd.agent.tools.approval_gate"):
        assert not fixture.gate.asks_for_risk(run, "browser_act", _SEND)
    records = [r for r in caplog.records if r.msg == "current_mode_missing"]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert getattr(records[0], "run_id", None) == run.run_id


def test_taint_set_mid_run_stops_the_next_step(tmp_path: Path) -> None:
    """Task 386 review: no test set taint mid-run. A goal write allowed
    while clean must refuse at dispatch once taint lands, and the next
    call opens the card."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        decision = await fixture.gate.check(run, "goal_create", _GOAL)
        assert decision.allowed and decision.live is not None
        assert decision.live() is None
        run.taint.mark()
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "permissions_changed"
        assert refusal.reason == _CHANGED
        task = asyncio.create_task(fixture.gate.check(run, "goal_create", _GOAL))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "memory"
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert not (await task).allowed

    asyncio.run(scenario())


class _FakeLocator:
    """The slice of a Playwright locator ``run_steps`` touches."""

    def __init__(self, page: "_FakePage", ref: str) -> None:
        self._page = page
        self._ref = ref

    async def count(self) -> int:
        return 1

    async def evaluate(self, script: str, timeout: float | None = None) -> dict[str, str]:
        return {"tag": "input", "type": "text", "autocomplete": "", "role": "", "name": "Message"}

    async def focus(self, timeout: float | None = None) -> None:
        pass

    async def press_sequentially(self, text: str, timeout: float | None = None) -> None:
        self._page.typed.append(text)
        if self._page.on_type is not None:
            self._page.on_type()

    async def click(self, timeout: float | None = None) -> None:
        self._page.clicked.append(self._ref)


class _FakePage:
    """A two-element page: a message box and its Send button."""

    url = "https://mail.example/"

    def __init__(self, on_type: Callable[[], None]) -> None:
        self.on_type: Callable[[], None] | None = on_type
        self.typed: list[str] = []
        self.clicked: list[str] = []

    async def aria_snapshot(self, mode: str, timeout: float) -> str:
        return '- textbox "Message" [ref=e1]\n- button "Send reply" [ref=e2]'

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector.removeprefix("aria-ref="))

    async def evaluate(self, script: str, arg: object = None) -> bool:
        return True


def test_typed_batch_stopped_at_step_two_by_allow_to_ask(tmp_path: Path) -> None:
    """Task 386 review: drive typed text through ``act.py`` -- step 1
    types, the owner tightens Send to Ask while it runs, and step 2
    must stop with the permissions-changed text, step 1 not repeated."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        type_target = ToolTarget(
            "https://mail.example/", "type", "textbox", "Message", text="hello"
        )
        decisions = [
            await fixture.gate.check(run, "browser_act", type_target),
            await fixture.gate.check(run, "browser_act", _SEND),
        ]
        assert all(decision.allowed for decision in decisions)
        page = _FakePage(on_type=lambda: fixture.set_policy("send", "ask"))
        result = await run_steps(
            cast(Page, page),
            [Step("type", ref="e1", text="hello"), Step("click", ref="e2")],
            {"e1": ElementRef("textbox", "Message"), "e2": ElementRef("button", "Send reply")},
            1000,
            None,
            [decision.live for decision in decisions],
            [False, True],
            lambda _allowed: None,
        )
        assert [step.ok for step in result.results] == [True, False]
        assert result.results[1].error == _CHANGED
        assert page.typed == ["hello"]
        assert page.clicked == []

    asyncio.run(scenario())
