"""The notifier honours the push switches and logs a suppressed push (task 334)."""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.approvals.types import Approval
from maxd.notify.notifier import PushNotifier
from maxd.providers.base import Done, Error
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, Run
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender, alerts

NOW = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)


def _approval() -> Approval:
    return Approval(
        id="approval-1",
        run_id="run-1",
        tool="fixture_send",
        category="send",
        summary="Send: Send reply",
        status="pending",
        categories=("send",),
        created_at="2026-12-15T09:00:00+00:00",
        decided_at=None,
        decided_by_device=None,
        conversation_id="conv-1",
    )


def _notifier(
    settings: Settings, preferences: PushPreferenceStore
) -> tuple[PushNotifier, RecordingSender]:
    devices = DeviceTokenStore(settings.database_path)
    devices.initialize()
    phone = devices.device_id(devices.create_device_token("fixture phone"))
    assert phone is not None
    devices.set_push_token(phone, DEVICE_A, "sandbox")
    sender = RecordingSender("sent")
    notifier = PushNotifier(
        sender,
        devices,
        ScheduleStore(settings.database_path),
        APPROVAL_SECONDS,
        RunWatchers(),
        preferences,
    )
    return notifier, sender


def test_an_approval_switch_off_suppresses_the_push_and_logs_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        preferences = PushPreferenceStore(settings.database_path)
        assert preferences.set("approval", False)["approval"] is False
        notifier, sender = _notifier(settings, preferences)
        with caplog.at_level(logging.INFO, logger="maxd.notify.notifier"):
            await notifier.approval_needed(_approval())
            await notifier.wait_idle()
        assert alerts(sender.sent) == []
        assert "push_suppressed" in caplog.text

    asyncio.run(scenario())


def test_a_finished_switch_off_suppresses_the_finished_and_failed_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        preferences = PushPreferenceStore(settings.database_path)
        assert preferences.set("finished", False)["finished"] is False
        notifier, sender = _notifier(settings, preferences)
        record = Run("run-1", "conv-1", "error", NOW.isoformat(), None, schedule_id="gone")
        await notifier.run_ended(record, Done(), "Done.", True)
        await notifier.run_ended(record, Error("transient", "boom"), "", True, schedule_failures=1)
        await notifier.wait_idle()
        assert alerts(sender.sent) == []

    asyncio.run(scenario())


def test_a_blocked_switch_off_suppresses_blocked_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        preferences = PushPreferenceStore(settings.database_path)
        assert preferences.set("blocked", False)["blocked"] is False
        notifier, sender = _notifier(settings, preferences)
        record = Run("run-1", "conv-1", "finished", NOW.isoformat(), None)
        await notifier.run_ended(record, Error("quota", "The window is used up."), "", True)
        await notifier.desktop_blocked(record, "Unlock the Mac first.", True)
        await notifier.wait_idle()
        assert alerts(sender.sent) == []

    asyncio.run(scenario())


def test_a_switched_off_push_does_not_stop_another_kind(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        preferences = PushPreferenceStore(settings.database_path)
        assert preferences.set("finished", False)["finished"] is False
        notifier, sender = _notifier(settings, preferences)
        # No switch covers a SOUL.md change, and blocked is still on.
        notifier.standing_changed("soul", "run-1", "conv-1")
        await notifier.approval_needed(_approval())
        record = Run("run-2", "conv-1", "finished", NOW.isoformat(), None)
        await notifier.run_ended(record, Error("quota", "The window is used up."), "", True)
        await notifier.wait_idle()
        assert sorted(str(payload["kind"]) for _, _, _, payload in alerts(sender.sent)) == [
            "approval",
            "run_blocked",
            "soul_changed",
        ]

    asyncio.run(scenario())


def test_the_switch_is_read_at_push_time(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        preferences = PushPreferenceStore(settings.database_path)
        notifier, sender = _notifier(settings, preferences)
        assert preferences.set("approval", False)["approval"] is False
        await notifier.approval_needed(_approval())
        await notifier.wait_idle()
        assert alerts(sender.sent) == []
        assert preferences.set("approval", True)["approval"] is True
        await notifier.approval_needed(_approval())
        await notifier.wait_idle()
        assert len(alerts(sender.sent)) == 1

    asyncio.run(scenario())
