"""Pushes switch on only when the settings, the key and HTTP/2 are all there."""

import asyncio
from pathlib import Path

import pytest

from maxd.approvals.broker import ApprovalBroker
from maxd.notify import sender as sender_module
from maxd.notify.sender import http2_available
from maxd.notify.service import build_notifier
from maxd.providers.secrets import Secrets
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore

_APNS = {
    "MAX_APNS_KEY_ID": "KEY1234567",
    "MAX_APNS_TEAM_ID": "TEAM123456",
    "MAX_APNS_TOPIC": "com.max.app",
}


def test_http2_is_reported_only_when_httpx_can_use_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def found(name: str) -> object:
        return object()

    def missing(name: str) -> None:
        return None

    monkeypatch.setattr(sender_module.importlib.util, "find_spec", found)
    assert http2_available() is True
    monkeypatch.setattr(sender_module.importlib.util, "find_spec", missing)
    assert http2_available() is False


def test_missing_apns_settings_leave_pushes_off(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        notifier = await build_notifier(
            settings,
            Secrets.system(),
            DeviceTokenStore(settings.database_path),
            ScheduleStore(settings.database_path),
            broker,
        )
        assert notifier is None
        assert broker.notify is None

    asyncio.run(scenario())


def test_a_missing_http2_package_leaves_pushes_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings.from_env({**_APNS, "MAX_DATA_DIR": str(tmp_path)})
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        monkeypatch.setattr("maxd.notify.service.http2_available", lambda: False)
        notifier = await build_notifier(
            settings,
            Secrets.system(),
            DeviceTokenStore(settings.database_path),
            ScheduleStore(settings.database_path),
            broker,
        )
        assert notifier is None
        assert broker.notify is None

    asyncio.run(scenario())
