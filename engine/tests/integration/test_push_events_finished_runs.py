"""Pushes for runs that ended with a reply, a failure or a lost streak."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from maxd.json_types import JsonObject
from maxd.providers.base import Done, Error, ErrorCode
from maxd.run_error_detail import INTERRUPTED_MESSAGE, STOPPED_MESSAGE
from maxd.schedules.models import SchedulePatch, ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, Run
from support.push_fixture import (
    DUE,
    NOW,
    PROMPT,
    PushFixture,
    alert,
    alerts,
    build,
    last_run_id,
    launch_slot,
    queue,
    settle,
    wait_finished,
    wait_sends,
)


def test_a_finished_scheduled_run_pushes_its_title_and_summary(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        run_id = queue(fixture)
        await wait_finished(fixture.settings, run_id)
        await settle(fixture)
        # The run ends before its push task starts, so wait for the push itself.
        await wait_sends(fixture.sender, 1)

        assert len(alerts(fixture.sender.sent)) == 1
        [_, environment, _, payload] = alerts(fixture.sender.sent)[0]
        assert environment == "sandbox"
        assert alert(payload)["title"] == PROMPT
        assert alert(payload)["body"] == "Checked the inbox: 3 new messages."
        aps = cast(JsonObject, payload["aps"])
        assert aps["category"] == "RUN_FINISHED"
        assert payload["run_id"] == run_id
        assert isinstance(payload["conversation_id"], str)

    asyncio.run(scenario())


def test_a_finished_run_without_a_schedule_pushes_the_localized_title(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        record = Run("run-1", "conv-1", "done", NOW.isoformat(), None, schedule_id="gone")
        await fixture.notifier.run_ended(record, Done(), "", True)
        await settle(fixture)
        await wait_sends(fixture.sender, 1)
        assert len(alerts(fixture.sender.sent)) == 1
        [_, _, _, payload] = alerts(fixture.sender.sent)[0]
        assert alert(payload) == {"title-loc-key": "Scheduled work", "body-loc-key": "Finished."}
        assert payload["run_id"] == "run-1"

    asyncio.run(scenario())


def test_a_sender_that_fails_never_fails_the_run(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), None, tokens=1)
        run_id = queue(fixture)
        finished = await wait_finished(fixture.settings, run_id)
        await settle(fixture)

        assert finished.status == "done"
        assert len(alerts(fixture.sender.sent)) == 1

    asyncio.run(scenario())


def test_an_unregistered_device_forgets_its_token(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "unregistered", tokens=1)
        run_id = queue(fixture)
        await wait_finished(fixture.settings, run_id)
        await settle(fixture)

        assert fixture.devices.push_targets() == []

    asyncio.run(scenario())


def test_no_device_token_means_no_sends_and_no_errors(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=0)
        run_id = queue(fixture)
        finished = await wait_finished(fixture.settings, run_id)
        await settle(fixture)

        assert finished.status == "done"
        assert alerts(fixture.sender.sent) == []

    asyncio.run(scenario())


def test_a_no_progress_or_silent_failure_pushes_no_engine_reason(tmp_path: Path) -> None:
    """Task 339 round-2 review: a failed scheduled run's push body is a
    localization key the phone resolves, whatever the error code, so the
    watchdog's English reason (tool names and all) is never push text.
    ``no_progress`` and the silence ``timed_out`` follow the same rule
    every other failure already did."""

    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        errors = [
            Error("no_progress", "Stopped: browser_act and browser_look alternate."),
            Error("timed_out", "Stopped: no output and no tool activity for 10 minutes."),
        ]
        for index, error in enumerate(errors):
            record = Run(
                f"run-{index}", "conv-1", "error", NOW.isoformat(), None, schedule_id="gone"
            )
            await fixture.notifier.run_ended(record, error, "", True, schedule_failures=1)
        await settle(fixture)
        await wait_sends(fixture.sender, 2)
        assert len(alerts(fixture.sender.sent)) == 2
        for (_, _, _, payload), error in zip(alerts(fixture.sender.sent), errors, strict=True):
            assert payload["kind"] == "run_failed"
            assert alert(payload) == {
                "title-loc-key": "Scheduled work",
                "body-loc-key": "This scheduled run failed.",
            }
            assert error.message not in str(payload)

    asyncio.run(scenario())


def test_a_chat_the_watchdog_stopped_pushes_a_fixed_body_without_the_tool(
    tmp_path: Path,
) -> None:
    """Task 339 review of 3c0a36fe: a chat run stopped as ``no_progress``
    pushed its English reason as the body, naming the tool it repeated
    ("Stopped: shell_poll has now returned the identical result 5 times in
    a row"). The push now carries a fixed key the phone words in en and tr,
    while other chat failures keep their own diagnostic."""

    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        reason = (
            "Stopped: shell_poll has now returned the identical result 5 times in a row, "
            "after a warning and a request to ask the owner."
        )
        record = Run("run-np", "conv-1", "error", NOW.isoformat(), None)
        await fixture.notifier.run_ended(record, Error("no_progress", reason), "", True)
        await settle(fixture)
        await wait_sends(fixture.sender, 1)
        [(_, _, _, payload)] = alerts(fixture.sender.sent)
        assert payload["kind"] == "run_finished"
        assert alert(payload) == {
            "body-loc-key": "Stopped: Max kept repeating the same step without getting further."
        }
        assert "shell_poll" not in json.dumps(payload)

    asyncio.run(scenario())


def test_an_interactive_run_pushes_its_finish_when_no_device_watches(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        conversation = ConversationStore(fixture.settings.database_path).create_conversation("Chat")
        fixture.launcher.interactive(conversation.id, "hello", None, ())
        run_id = last_run_id(fixture.settings)
        await wait_finished(fixture.settings, run_id)
        await settle(fixture)
        await wait_sends(fixture.sender, 1)

        [_, _, _, payload] = alerts(fixture.sender.sent)[0]
        assert payload["kind"] == "run_finished"
        assert payload["run_id"] == run_id
        assert payload["conversation_id"] == conversation.id
        assert alert(payload)["body"] == "Checked the inbox: 3 new messages."

    asyncio.run(scenario())


def test_an_interactive_run_a_device_watches_pushes_no_alert(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        conversation = ConversationStore(fixture.settings.database_path).create_conversation("Chat")
        run_id = fixture.launcher.interactive(conversation.id, "hello", None, ())
        assert run_id is not None
        with fixture.watchers.watching(run_id):
            await wait_finished(fixture.settings, run_id)
            await settle(fixture)

        assert alerts(fixture.sender.sent) == []

    asyncio.run(scenario())


def test_an_interactive_run_whose_end_a_device_read_pushes_no_alert(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        conversation = ConversationStore(fixture.settings.database_path).create_conversation("Chat")
        run_id = fixture.launcher.interactive(conversation.id, "hello", None, ())
        assert run_id is not None
        # The reader took the run's terminal event and then closed its stream.
        fixture.watchers.delivered(run_id)
        await wait_finished(fixture.settings, run_id)
        await settle(fixture)

        assert alerts(fixture.sender.sent) == []

    asyncio.run(scenario())


def test_a_chat_run_the_owner_stopped_pushes_no_alert(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        conversation = ConversationStore(fixture.settings.database_path).create_conversation("Chat")
        run_id = fixture.launcher.interactive(conversation.id, "hello", None, ())
        assert run_id is not None
        record = await wait_finished(fixture.settings, run_id)
        await settle(fixture)
        before = len(alerts(fixture.sender.sent))

        # The owner's own Stop, and the engine restarting, are not news.
        await fixture.notifier.run_ended(record, Error("interrupted", STOPPED_MESSAGE), "", True)
        restarted = Error("interrupted", INTERRUPTED_MESSAGE)
        await fixture.notifier.run_ended(record, restarted, "", True)
        await settle(fixture)

        assert len(alerts(fixture.sender.sent)) == before

    asyncio.run(scenario())


def test_a_chat_run_blocked_by_its_window_pushes_the_window_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        conversation = ConversationStore(fixture.settings.database_path).create_conversation("Chat")
        run_id = fixture.launcher.interactive(conversation.id, "hello", None, ())
        assert run_id is not None
        record = await wait_finished(fixture.settings, run_id)
        await settle(fixture)
        before = len(alerts(fixture.sender.sent))

        blocked = Error("quota", "The five-hour limit is used up.", resets_at=1796883000)
        await fixture.notifier.run_ended(record, blocked, "", True)
        await fixture.notifier.run_ended(record, blocked, "", True)
        await settle(fixture)

        # The used-up window keeps its own once-per-window push, and the
        # chat failure adds nothing beside it.
        assert len(alerts(fixture.sender.sent)) == before + 1
        [_, _, _, payload] = alerts(fixture.sender.sent)[before]
        assert payload["kind"] == "run_blocked"
        assert payload["run_id"] == run_id

    asyncio.run(scenario())


def test_the_first_failure_pushes_the_streak_stays_silent_and_the_tenth_turns_it_off(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        error = Error("unavailable", "provider failed")
        fixture = build(Settings(data_dir=tmp_path), error, "sent", tokens=1)
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="cron", cron="5 9 * * *", approval_mode="full_auto"),
            NOW,
        )

        for day in range(10):
            await launch_slot(fixture, schedule.id, DUE + timedelta(days=day))
            stored = fixture.schedules.get(schedule.id)
            assert stored is not None
            assert stored.consecutive_failures == day + 1
            assert stored.enabled is (day < 9)

        # Two pushes in ten failures: the first, and the final one.
        assert [payload["kind"] for _, _, _, payload in alerts(fixture.sender.sent)] == [
            "run_failed",
            "schedule_disabled",
        ]
        first, final = alerts(fixture.sender.sent)
        assert alert(first[3]) == {
            "title": PROMPT,
            "body-loc-key": "This scheduled run failed.",
        }
        assert first[3]["schedule_id"] == schedule.id
        assert alert(final[3])["body-loc-key"] == (
            "It failed 10 times in a row, so Max turned this schedule off."
        )

        # Switching it back on starts the streak again from zero.
        switched = fixture.schedules.patch(schedule.id, SchedulePatch(enabled=True), NOW)
        assert switched is not None
        assert switched.enabled
        assert switched.consecutive_failures == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("code", ["auth", "entitlement", "transient"])
def test_ten_account_or_network_failures_leave_the_schedule_on(
    tmp_path: Path, code: ErrorCode
) -> None:
    """Task 421 (D4): account/network state is not the schedule's fault,
    so ten in a row neither feed the streak nor switch it off."""

    async def scenario() -> None:
        fixture = build(
            Settings(data_dir=tmp_path), Error(code, "provider failed"), "sent", tokens=1
        )
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="cron", cron="5 9 * * *", approval_mode="full_auto"),
            NOW,
        )

        for day in range(10):
            await launch_slot(fixture, schedule.id, DUE + timedelta(days=day))

        stored = fixture.schedules.get(schedule.id)
        assert stored is not None
        assert stored.enabled
        assert stored.consecutive_failures == 0

    asyncio.run(scenario())


def test_a_success_resets_the_streak_and_a_blocked_run_never_feeds_it(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="cron", cron="5 9 * * *", approval_mode="full_auto"),
            NOW,
        )
        assert fixture.schedules.record_failure(schedule.id) == 1
        assert fixture.schedules.record_failure(schedule.id) == 2

        await launch_slot(fixture, schedule.id, DUE)
        stored = fixture.schedules.get(schedule.id)
        assert stored is not None
        assert stored.consecutive_failures == 0

        blocked = build(
            Settings(data_dir=tmp_path),
            Error("quota", "The five-hour limit is used up."),
            "sent",
            tokens=1,
        )
        await launch_slot(blocked, schedule.id, DUE + timedelta(days=1))
        stored = blocked.schedules.get(schedule.id)
        assert stored is not None
        assert stored.consecutive_failures == 0
        assert stored.enabled

    asyncio.run(scenario())


class _TaskView:
    def __init__(self, tasks: dict[str, asyncio.Future[None]]) -> None:
        self._tasks = tasks

    @property
    def tasks(self) -> list[asyncio.Future[None]]:
        return list(self._tasks.values())


class _IdleNotifier:
    async def wait_idle(self) -> None:
        return None


def test_settle_waits_for_the_finished_runs_done_callback() -> None:
    """Task 700: found under parallel load as a flaky push-streak test.

    A finished run task stays in ``launcher.tasks`` until its launcher done
    callback runs; that callback frees the schedule slot. ``settle`` used to
    skip done tasks without yielding, so the next slot of the same schedule
    could be queued as if the old run were still in flight and the streak
    assertion then saw the previous count.
    """

    async def scenario() -> None:
        done: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        tasks = {"run-1": done}
        done.add_done_callback(lambda _: tasks.pop("run-1", None))
        fake = SimpleNamespace(launcher=_TaskView(tasks), notifier=_IdleNotifier())
        fixture = cast(PushFixture, fake)
        done.set_result(None)
        await settle(fixture)
        assert tasks == {}

    asyncio.run(scenario())
