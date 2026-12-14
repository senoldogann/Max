"""A schedule deleted while its run is in progress (task 386, second
re-check).

``DELETE /v1/schedules/{id}`` removes the schedule's row while its run
goes on. The run's current mode was read through an inner join on that
row, so the delete made the read come back empty and the run fell back
to the mode it started with: a narrowing the owner made mid-run was
undone by deleting the schedule. The gate, broker, policy store and
schedule store are the real ones.
"""

import asyncio
import logging
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store.chat_queue import claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from support.policy_fixture import PolicyFixture

_SEND = ToolTarget("https://mail.example/", "click", "button", "Send reply")
#: What the owner narrows to Ask Risky before deleting the schedule.
_NARROWINGS: dict[str, str | None] = {
    "the chat": "UPDATE conversations SET approval_mode = 'ask_risky' WHERE id = :chat",
    "the schedule": "UPDATE schedules SET approval_mode = 'ask_risky' WHERE id = :schedule",
    "nothing": None,
}


@dataclass(frozen=True, slots=True)
class _Fired:
    """A Full Auto schedule whose run is in progress."""

    run: RunContext
    schedule_id: str
    conversation_id: str
    schedules: ScheduleStore


def _fire_full_auto_schedule(fixture: PolicyFixture) -> _Fired:
    due = datetime(2026, 12, 12, 18, 5, tzinfo=UTC)
    schedules = ScheduleStore(fixture.settings.database_path)
    schedule = schedules.create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=due, approval_mode="full_auto"),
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
    # A scheduled run queues in its home chat (task 566); claiming it
    # is what binds its mode and start rule and starts it.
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
    return _Fired(run, schedule.id, record.conversation_id, schedules)


@pytest.mark.parametrize("narrowed", list(_NARROWINGS))
def test_deleting_the_schedule_mid_run_leaves_the_run_asking(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, narrowed: str
) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        fired = _fire_full_auto_schedule(fixture)
        decision = await fixture.gate.check(fired.run, "browser_act", _SEND)
        assert decision.allowed and decision.live is not None
        assert decision.live() is None
        narrowing = _NARROWINGS[narrowed]
        if narrowing is not None:
            with sqlite3.connect(fixture.settings.database_path) as db:
                db.execute(
                    narrowing, {"chat": fired.conversation_id, "schedule": fired.schedule_id}
                )
            assert fixture.gate.asks_for_risk(fired.run, "browser_act", _SEND)
        assert fired.schedules.delete(fired.schedule_id)
        with caplog.at_level(logging.WARNING, logger="maxd.store.run_mode"):
            mode = fixture.policy.current_mode(fired.run.run_id, fired.schedule_id)
        assert mode == "ask_risky"
        # The log says why this run now asks.
        (record,) = [r for r in caplog.records if r.msg == "schedule_missing_mid_run"]
        assert getattr(record, "run_id", None) == fired.run.run_id
        assert getattr(record, "schedule_id", None) == fired.schedule_id
        assert fixture.gate.asks_for_risk(fired.run, "browser_act", _SEND)
        refusal = decision.live()
        assert refusal is not None
        assert refusal.kind == "permissions_changed"

    asyncio.run(scenario())
