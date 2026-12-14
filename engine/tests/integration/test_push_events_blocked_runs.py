"""Pushes for runs that did not finish: a used-up window, an internal run,
a timeout and a slot that was too late.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import cast

from maxd.agent.run_tokens import RunTokens
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.notify.notifier import drain
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store.activity import ActivityStore
from maxd.store.policy import PolicyStore
from support.push_fixture import (
    DUE,
    NOW,
    PROMPT,
    alert,
    build,
    desktop_ready,
    last_run_id,
    queue,
    settle,
    wait_finished,
    wait_sends,
)


def test_a_used_up_usage_window_pushes_a_blocked_run_once_per_window(tmp_path: Path) -> None:
    async def scenario() -> None:
        error = Error("quota", "The five-hour limit is used up.", resets_at=1796883000)
        fixture = build(Settings(data_dir=tmp_path), error, "sent", tokens=1)
        run_id = queue(fixture)
        await wait_finished(fixture.settings, run_id)
        await settle(fixture)
        # The run ends before its push task starts, so wait for the push itself.
        await wait_sends(fixture.sender, 1)

        [_, _, _, payload] = fixture.sender.sent[0]
        assert alert(payload)["title-loc-key"] == "Max is blocked"
        assert alert(payload)["body"] == "The five-hour limit is used up."
        aps = cast(JsonObject, payload["aps"])
        assert aps["category"] == "RUN_BLOCKED"
        assert payload["run_id"] == run_id
        assert payload["resets_at"] == 1796883000

        # A second run in the same window adds no second push.
        second = queue(fixture)
        await wait_finished(fixture.settings, second)
        await settle(fixture)
        assert len(fixture.sender.sent) == 1

    asyncio.run(scenario())


def test_a_finished_run_ends_the_window_so_the_next_block_pushes_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        record = await wait_finished(fixture.settings, queue(fixture))
        await settle(fixture)
        before = len(fixture.sender.sent)
        # The provider words every used-up window the same way.
        blocked = Error("quota", "Usage limit reached.")

        await fixture.notifier.run_ended(record, blocked, "", True)
        await fixture.notifier.run_ended(record, blocked, "", True)
        await settle(fixture)
        assert len(fixture.sender.sent) == before + 1

        # A run finishes: the window is over, and the next block pushes again.
        await fixture.notifier.run_ended(record, Done(), "ok", True)
        await fixture.notifier.run_ended(record, blocked, "", True)
        await settle(fixture)
        blocked_pushes = [
            sent
            for sent in fixture.sender.sent[before:]
            if alert(sent[3]).get("title-loc-key") == "Max is blocked"
        ]
        assert len(blocked_pushes) == 2

    asyncio.run(scenario())


def test_an_internal_run_never_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        run_id = queue(fixture)
        record = await wait_finished(fixture.settings, run_id)
        await settle(fixture)
        before = len(fixture.sender.sent)

        blocked = Error("quota", "The five-hour limit is used up.")
        await fixture.notifier.run_ended(record, blocked, "", False)
        await settle(fixture)
        assert len(fixture.sender.sent) == before

    asyncio.run(scenario())


class _HangingProvider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("working")
        await asyncio.Event().wait()
        yield Done()


def test_a_timed_out_scheduled_run_counts_and_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        launcher = RunLauncher(
            fixture.settings,
            _HangingProvider(),
            desktop_ready,
            RunToolAccess(
                "http://127.0.0.1:1/mcp",
                RunTokens(),
                True,
                PolicyStore(fixture.settings.database_path),
            ),
            fixture.broker,
            RunLimits(
                chat_seconds=60,
                scheduled_seconds=0.05,
                tidy_seconds=60,
                text_job_seconds=60,
                scheduled_concurrency=2,
                advance_retry_seconds=(0.0, 0.0, 0.0),
            ),
            lambda: DUE,
            None,
            disabled_keep_awake(),
        )
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="once", run_at=DUE, approval_mode="full_auto"),
            NOW,
        )
        launcher.scheduled(DueSlot(schedule, DUE))
        run = await wait_finished(fixture.settings, last_run_id(fixture.settings))
        await drain(set(launcher.tasks))
        await fixture.notifier.wait_idle()
        # The timeout handler ends the run in a task of its own, so these
        # task sets can be empty while the push is still on its way.
        await wait_sends(fixture.sender, 1)

        assert run.status == "error"
        stored = fixture.schedules.get(schedule.id)
        assert stored is not None
        assert stored.consecutive_failures == 1
        [_, _, _, payload] = fixture.sender.sent[0]
        assert payload["kind"] == "run_failed"
        assert alert(payload)["body-loc-key"] == "This scheduled run failed."
        await launcher.close()

    asyncio.run(scenario())


def test_a_one_off_more_than_seven_days_late_is_skipped_with_an_activity_row(
    tmp_path: Path,
) -> None:
    fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
    run_at = DUE - timedelta(days=8)
    schedule = fixture.schedules.create(
        ScheduleSpec(prompt=PROMPT, kind="once", run_at=run_at, approval_mode="full_auto"),
        run_at - timedelta(days=1),
    )

    fixture.launcher.scheduled(DueSlot(schedule, run_at))

    # No run launched, no push; the skip itself is the Activity row,
    # and offering the slot again records nothing twice.
    assert fixture.sender.sent == []
    stored = fixture.schedules.get(schedule.id)
    assert stored is not None
    assert stored.last_slot == run_at
    assert stored.consecutive_failures == 0
    fixture.launcher.scheduled(DueSlot(stored, run_at))
    rows = ActivityStore(fixture.settings.database_path).list_items(10)
    assert len(rows) == 1
    assert rows[0].title == PROMPT
    assert rows[0].state == "failed"
    assert rows[0].error_code == "too_late"
    assert rows[0].detail == "Skipped: this scheduled run was more than 7 days late."
