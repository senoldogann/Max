"""Foreground presence suppresses non-answer pushes (task 884, slice 2)."""

import asyncio
from pathlib import Path

from maxd.approvals.types import Approval
from maxd.live.control import Presence, parse_control
from maxd.notify.notifier import PushNotifier
from maxd.notify.presence import PRESENCE_EXPIRY_SECONDS, ClientPresence
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender


def test_a_client_that_never_reports_never_counts() -> None:
    presence = ClientPresence(clock=lambda: 100.0)
    assert not presence.any_foreground()


def test_a_foreground_report_expires_and_background_clears_at_once() -> None:
    now = [100.0]
    presence = ClientPresence(clock=lambda: now[0])
    presence.report(1, foreground=True)
    assert presence.any_foreground()
    now[0] += PRESENCE_EXPIRY_SECONDS - 1
    assert presence.any_foreground()
    now[0] += 2
    assert not presence.any_foreground()
    presence.report(1, foreground=True)
    presence.report(2, foreground=True)
    presence.report(1, foreground=False)
    assert presence.any_foreground()  # device 2 still counts
    presence.report(2, foreground=False)
    assert not presence.any_foreground()


def test_the_live_socket_parses_a_presence_report() -> None:
    assert parse_control({"presence": "foreground"}) == Presence(foreground=True)
    assert parse_control({"presence": "background"}) == Presence(foreground=False)
    assert isinstance(parse_control({"presence": "away"}), str)
    assert isinstance(parse_control({"presence": "foreground", "stop": True}), str)


def _approval() -> Approval:
    return Approval(
        id="approval-1",
        run_id="run-1",
        tool="browser_act",
        category="web_browsing",
        summary="Pay the invoice",
        status="pending",
        categories=("web_browsing",),
        created_at="2026-12-16T09:00:00+00:00",
        decided_at=None,
        decided_by_device=None,
        conversation_id="conv-1",
        title_key="browser_submit_form",
    )


def test_foreground_suppresses_alerts_but_never_answer_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        devices = DeviceTokenStore(settings.database_path)
        devices.initialize()
        phone = devices.device_id(devices.create_device_token("fixture phone"))
        assert phone is not None
        devices.set_push_token(phone, DEVICE_A, "sandbox")
        sender = RecordingSender("sent")
        presence = ClientPresence()
        notifier = PushNotifier(
            sender,
            devices,
            ScheduleStore(settings.database_path),
            APPROVAL_SECONDS,
            RunWatchers(),
            PushPreferenceStore(settings.database_path),
            presence=presence,
        )
        presence.report(phone, foreground=True)
        notifier.standing_changed("soul", "run-1", "conv-1")
        await notifier.wait_idle()
        assert sender.sent == []
        # An approval and owner help still go, with their wake-ups.
        await notifier.approval_needed(_approval())
        await notifier.help_needed("help-1", "captcha", "run-1", "conv-1")
        await notifier.wait_idle()
        assert len(sender.sent) == 3
        # Once the client leaves the foreground, alerts go again.
        presence.report(phone, foreground=False)
        notifier.standing_changed("identity", "run-2", "conv-1")
        await notifier.wait_idle()
        assert len(sender.sent) == 4

    asyncio.run(scenario())
