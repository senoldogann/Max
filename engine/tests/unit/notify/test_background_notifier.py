"""Task 407: events also send a silent wake-up beside any alert push."""

import asyncio
from pathlib import Path

from maxd.approvals.types import Approval
from maxd.notify.notifier import PushNotifier
from maxd.providers.base import Done
from maxd.run_watchers import RunWatchers
from maxd.secret_requests.types import SecretRequest
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, Run
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender, Sent


def _notifier(tmp_path: Path) -> tuple[PushNotifier, RecordingSender]:
    settings = Settings(data_dir=tmp_path)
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
        PushPreferenceStore(settings.database_path),
    )
    return notifier, sender


def _background(sent: list[Sent]) -> list[Sent]:
    return [item for item in sent if item[3].get("kind") == "background"]


def test_an_approval_also_wakes_the_phone_without_content(tmp_path: Path) -> None:
    async def scenario() -> list[Sent]:
        notifier, sender = _notifier(tmp_path)
        approval = Approval(
            id="approval-1",
            run_id="run-1",
            tool="browser_act",
            category="send",
            summary="Pay the invoice",
            status="pending",
            categories=("send",),
            created_at="2026-12-15T09:00:00+00:00",
            decided_at=None,
            decided_by_device=None,
            conversation_id="conv-1",
        )
        await notifier.approval_needed(approval)
        await notifier.wait_idle()
        return sender.sent

    sent = asyncio.run(scenario())
    [(_, _, options, payload)] = _background(sent)
    assert options.push_type == "background"
    assert options.collapse_id == "conv-1"
    assert payload["event"] == "approval"
    assert payload["approval_id"] == "approval-1"
    assert "Pay the invoice" not in str(payload)


def test_a_watched_reply_still_wakes_the_phone(tmp_path: Path) -> None:
    """The Mac watching a run must not leave a closed phone stale."""

    async def scenario() -> list[Sent]:
        notifier, sender = _notifier(tmp_path)
        record = Run("run-1", "conv-1", "done", "2026-12-15T09:00:00+00:00", None)
        await notifier.run_ended(record, Done(), "The reply text", owner_visible=True)
        await notifier.wait_idle()
        return sender.sent

    sent = asyncio.run(scenario())
    [(_, _, options, payload)] = _background(sent)
    assert options.push_type == "background"
    assert payload["event"] == "reply"
    assert payload["conversation_id"] == "conv-1"
    assert "The reply text" not in str(payload)


def test_a_secret_card_also_wakes_the_phone_without_the_site(tmp_path: Path) -> None:
    async def scenario() -> list[Sent]:
        notifier, sender = _notifier(tmp_path)
        request = SecretRequest(
            id="request-1",
            run_id="run-1",
            label="Password",
            reason="Sign in",
            site="example.com",
            kind="password",
            status="pending",
            entry_ref=None,
            created_at="2026-12-15T09:00:00+00:00",
            decided_at=None,
            decided_by_device=None,
            conversation_id="conv-1",
        )
        await notifier.secret_needed(request)
        await notifier.wait_idle()
        return sender.sent

    sent = asyncio.run(scenario())
    [(_, _, options, payload)] = _background(sent)
    assert options.push_type == "background"
    assert payload["event"] == "secret_request"
    assert payload["request_id"] == "request-1"
    assert "example.com" not in str(payload)
