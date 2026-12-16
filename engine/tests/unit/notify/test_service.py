"""Pushes switch on only when the settings, the key and HTTP/2 are all there."""

import asyncio
import base64
import json
import math
import time
from pathlib import Path
from typing import cast

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from maxd.approvals.broker import ApprovalBroker
from maxd.notify import sender as sender_module
from maxd.notify import service as service_module
from maxd.notify.notifier import PushNotifier
from maxd.notify.sender import Delivery, PushOptions, http2_available
from maxd.notify.service import build_notifier
from maxd.notify.token import ProviderToken
from maxd.providers.secrets import SecretReadError, Secrets
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore

_APNS = {
    "MAX_APNS_KEY_ID": "KEY1234567",
    "MAX_APNS_TEAM_ID": "TEAM123456",
    "MAX_APNS_TOPIC": "com.max.app",
}


class _FixedSecrets(Secrets):
    def __init__(self, value: str | None, error: SecretReadError | None) -> None:
        super().__init__({}, None)
        self._value = value
        self._error = error

    async def get(self, account: str, env_name: str) -> str | None:
        if self._error is not None:
            raise self._error
        return self._value


_ASKED: list[ProviderToken] = []


class _SenderSpy:
    """The real sender is replaced, so the token it would sign is visible here."""

    def __init__(
        self,
        config: object,
        token: ProviderToken,
        transport: object,
        sleep: object,
    ) -> None:
        self.token = token
        _ASKED.append(token)
        self.sent: list[str] = []

    async def send(
        self, device_token: str, environment: str, options: PushOptions, payload: object
    ) -> Delivery:
        self.sent.append(device_token)
        return "sent"

    async def aclose(self) -> None:
        return None


def _pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")


def _claims(raw: str) -> dict[str, object]:
    part = raw.split(".")[1]
    value: object = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def _settings(tmp_path: Path, env: dict[str, str]) -> Settings:
    return Settings.from_env({**_APNS, **env, "MAX_DATA_DIR": str(tmp_path)})


async def _build(settings: Settings, secrets: Secrets) -> object:
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 600.0)
    return await build_notifier(
        settings,
        secrets,
        DeviceTokenStore(settings.database_path),
        ScheduleStore(settings.database_path),
        broker,
        RunWatchers(),
    )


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
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 600.0)
        notifier = await build_notifier(
            settings,
            _FixedSecrets(_pem(), None),
            DeviceTokenStore(settings.database_path),
            ScheduleStore(settings.database_path),
            broker,
            RunWatchers(),
        )
        assert notifier is None
        assert broker.notify is None

    asyncio.run(scenario())


def test_a_missing_http2_package_leaves_pushes_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        monkeypatch.setattr(service_module, "http2_available", lambda: False)
        assert await _build(_settings(tmp_path, {}), _FixedSecrets(_pem(), None)) is None

    asyncio.run(scenario())


def test_a_missing_key_leaves_pushes_off(tmp_path: Path) -> None:
    async def scenario() -> None:
        assert await _build(_settings(tmp_path, {}), _FixedSecrets(None, None)) is None
        error = SecretReadError(1, None)
        assert await _build(_settings(tmp_path, {}), _FixedSecrets(None, error)) is None

    asyncio.run(scenario())


def test_an_unusable_key_turns_pushes_off_at_startup(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        with caplog.at_level("INFO"):
            notifier = await _build(_settings(tmp_path, {}), _FixedSecrets("not a key", None))
        assert notifier is None
        [record] = [record for record in caplog.records if record.msg == "push_disabled"]
        assert cast("dict[str, object]", vars(record))["reason"] == "TokenKeyError"

    asyncio.run(scenario())


def test_the_hex_key_from_the_keychain_is_decoded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        _ASKED.clear()
        monkeypatch.setattr(service_module, "ApnsSender", _SenderSpy)
        pem = _pem()
        notifier = await _build(_settings(tmp_path, {}), _FixedSecrets(pem.encode().hex(), None))
        assert notifier is not None
        assert _ASKED, "the sender grew with a decodable key"

    asyncio.run(scenario())


def test_the_issued_at_is_wall_clock_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        _ASKED.clear()
        monkeypatch.setattr(service_module, "ApnsSender", _SenderSpy)
        before = math.floor(time.time())
        assert await _build(_settings(tmp_path, {}), _FixedSecrets(_pem(), None)) is not None
        [token] = _ASKED
        issued = _claims(token.token())["iat"]
        after = math.ceil(time.time())
        assert isinstance(issued, int)
        # A monotonic clock would give seconds since boot, not this.
        assert before <= issued <= after

    asyncio.run(scenario())


def test_build_wires_live_activity_and_sweeps_an_empty_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 617 hooks: build constructs the wiring and starts the startup
    sweep in the background; on an empty store it sends nothing."""

    async def scenario() -> None:
        spies: list[_SenderSpy] = []

        def spy(*args: object) -> _SenderSpy:
            made = _SenderSpy(*cast("tuple[object, ProviderToken, object, object]", args))
            spies.append(made)
            return made

        monkeypatch.setattr(service_module, "ApnsSender", spy)
        built = await _build(_settings(tmp_path, {}), _FixedSecrets(_pem(), None))
        notifier = cast("PushNotifier | None", built)
        assert notifier is not None
        await notifier.wait_idle()  # the background sweep drains here
        assert spies and spies[0].sent == []
        await notifier.close()

    asyncio.run(scenario())
