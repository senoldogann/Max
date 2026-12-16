"""Task 838: a MaxAgent crash loop reaches the owner's phone once."""

import asyncio
import logging
from pathlib import Path
from typing import cast

import pytest

from maxd.diagnostics.crash_loop import CRASH_LOOP_MARKER, consume_crash_loop, read_crash_loop
from maxd.json_types import JsonObject
from maxd.notify.notifier import PushNotifier
from maxd.notify.payloads import CRASH_LOOP_BODY_KEY, KIND_ENGINE_CRASH_LOOP
from maxd.notify.presence import ClientPresence
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender


def _notifier(
    tmp_path: Path, presence: ClientPresence | None = None
) -> tuple[PushNotifier, RecordingSender, int]:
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
        presence=presence,
    )
    return notifier, sender, phone


def test_a_crash_loop_marker_sends_one_push_and_clears(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    marker = logs / CRASH_LOOP_MARKER
    marker.write_text("4\n")
    marker.chmod(0o600)
    presence = ClientPresence()
    notifier, sender, phone = _notifier(tmp_path, presence)
    presence.report(phone, foreground=True)

    async def scenario() -> tuple[bool, bool]:
        first = await consume_crash_loop(logs, notifier)
        assert sender.sent
        return first, await consume_crash_loop(logs, notifier)

    with caplog.at_level(logging.WARNING):
        first, second = asyncio.run(scenario())
    assert (first, second) == (True, False)
    assert len(sender.sent) == 1
    payload = sender.sent[0][3]
    assert payload["kind"] == KIND_ENGINE_CRASH_LOOP
    assert payload["starts_last_10m"] == 4
    alert = cast(JsonObject, cast(JsonObject, payload["aps"])["alert"])
    assert alert == {"loc-key": CRASH_LOOP_BODY_KEY, "loc-args": ["4"]}
    assert not marker.exists()
    warnings = [r for r in caplog.records if r.getMessage() == "engine_crash_loop"]
    assert len(warnings) == 1
    assert vars(warnings[0])["starts_last_10m"] == 4


def test_only_a_private_regular_trigger_marker_is_read(tmp_path: Path) -> None:
    target = tmp_path / "other"
    target.write_text("4\n")
    marker = tmp_path / CRASH_LOOP_MARKER
    marker.symlink_to(target)
    assert read_crash_loop(tmp_path) is None
    marker.unlink()
    marker.mkdir()
    assert read_crash_loop(tmp_path) is None
    marker.rmdir()
    for text in ("", "three\n", "2\n", "4\n", "9" * 40 + "\n"):
        marker.write_text(text)
        assert read_crash_loop(tmp_path) is None
    marker.write_text("4\n")
    assert read_crash_loop(tmp_path) == 4
