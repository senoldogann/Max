"""Every push carries the app badge: the needs-you list length (task 334).

The badge is read when the push is built, so the icon and the list agree:
an approval that waits counts, a run blocked on a used-up window counts, and
a push after nothing waits carries 0.
"""

import asyncio
import sqlite3
import threading
from pathlib import Path
from typing import cast

import pytest

from maxd.approvals.types import ApprovalRequest
from maxd.json_types import JsonObject
from maxd.needs_you import read_needs_you
from maxd.notify.notifier import PushNotifier
from maxd.providers.base import Error
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender, alerts


def _badge(payload: JsonObject) -> object:
    aps = cast(JsonObject, payload["aps"])
    return aps.get("badge")


def _notifier(tmp_path: Path) -> tuple[Settings, PushNotifier, RecordingSender]:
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
    return settings, notifier, sender


def _a_blocked_run(settings: Settings) -> None:
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation("Summarize the inbox")
    runs = RunStore(settings.database_path)
    run = runs.create_run(conversation.id)
    assert runs.try_end_run(run.id, Error(code="quota", message="The usage window is used up."))


def _a_waiting_approval(settings: Settings) -> str:
    conversation = ConversationStore(settings.database_path).create_conversation("Pay the invoice")
    run = RunStore(settings.database_path).create_run(conversation.id)
    approval = ApprovalStore(settings.database_path).open(
        ApprovalRequest(
            run_id=run.id,
            tool="fixture_send",
            category="send",
            categories=("send",),
            summary="Send: Send reply to Ada",
            target={},
        )
    )
    assert approval is not None
    return approval.id


def _push(settings: Settings, notifier: PushNotifier, sender: RecordingSender) -> JsonObject:
    async def scenario() -> JsonObject:
        notifier.standing_changed("soul", "run-1", "conv-1")
        await notifier.wait_idle()
        assert len(sender.sent) == 1
        return sender.sent[0][3]

    payload = asyncio.run(scenario())
    assert _badge(payload) == read_needs_you(settings.database_path).count
    return payload


def test_a_push_with_nothing_waiting_carries_badge_zero(tmp_path: Path) -> None:
    settings, notifier, sender = _notifier(tmp_path)
    payload = _push(settings, notifier, sender)
    assert payload["kind"] == "soul_changed"
    assert _badge(payload) == 0


def test_a_push_carries_the_count_of_everything_that_waits(tmp_path: Path) -> None:
    settings, notifier, sender = _notifier(tmp_path)
    _a_waiting_approval(settings)
    _a_blocked_run(settings)
    payload = _push(settings, notifier, sender)
    assert _badge(payload) == 2
    assert read_needs_you(settings.database_path).count == 2


def test_a_push_reads_its_store_state_off_the_loop_and_in_one_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, notifier, sender = _notifier(tmp_path)
    for _ in range(20):
        _a_blocked_run(settings)
    threads: list[int] = []
    real_connect = sqlite3.connect

    def counting(*args: object, **kwargs: object) -> sqlite3.Connection:
        threads.append(threading.get_ident())
        return real_connect(*args, **kwargs)  # type: ignore[arg-type]

    async def scenario() -> int:
        loop_thread = threading.get_ident()
        monkeypatch.setattr(sqlite3, "connect", counting)
        notifier.standing_changed("soul", "run-1", "conv-1")
        await notifier.wait_idle()
        assert len(sender.sent) == 1
        return loop_thread

    loop_thread = asyncio.run(scenario())
    assert _badge(sender.sent[0][3]) == 20
    assert threads
    assert loop_thread not in threads
    assert len(threads) <= 5


def test_an_approval_push_carries_the_badge_and_it_drops_after_the_decision(tmp_path: Path) -> None:
    async def scenario() -> tuple[object, object]:
        settings, notifier, sender = _notifier(tmp_path)
        approval_id = _a_waiting_approval(settings)
        [approval] = ApprovalStore(settings.database_path).list(["pending"], 1)
        await notifier.approval_needed(approval)
        await notifier.wait_idle()
        assert len(alerts(sender.sent)) == 1
        approval_badge = _badge(alerts(sender.sent)[0][3])
        ApprovalStore(settings.database_path).expire(approval_id)
        notifier.standing_changed("soul", "run-2", "conv-2")
        await notifier.wait_idle()
        assert len(alerts(sender.sent)) == 2
        return approval_badge, _badge(alerts(sender.sent)[1][3])

    assert asyncio.run(scenario()) == (1, 0)
