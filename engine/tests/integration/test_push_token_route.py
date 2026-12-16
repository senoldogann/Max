"""PUT /v1/devices/me/push-token stores only the calling device's token."""

from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api.app import create_app
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

_PATH = "/v1/devices/me/push-token"


def _app(tmp_path: Path) -> tuple[httpx.Client, DeviceTokenStore, str, str]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    tokens = DeviceTokenStore(settings.database_path)
    phone = tokens.create_device_token("phone")
    tablet = tokens.create_device_token("tablet")
    return cast(httpx.Client, TestClient(app)), tokens, phone, tablet


def test_a_device_stores_and_replaces_only_its_own_token(tmp_path: Path) -> None:
    client, tokens, phone, tablet = _app(tmp_path)
    with client:
        first = client.put(
            _PATH,
            json={"token": "AB" * 32, "environment": "sandbox"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
        )
        assert first.status_code == 204 and not first.content
        assert [(target.token, target.environment) for target in tokens.push_targets()] == [
            ("ab" * 32, "sandbox")
        ]

        second = client.put(
            _PATH,
            json={"token": "cd" * 32, "environment": "production"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {tablet}"},
        )
        assert second.status_code == 204
        assert sorted((target.token, target.environment) for target in tokens.push_targets()) == [
            ("ab" * 32, "sandbox"),
            ("cd" * 32, "production"),
        ]

        replaced = client.put(
            _PATH,
            json={"token": "12" * 32, "environment": "production"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
        )
        assert replaced.status_code == 204
        assert sorted((target.token, target.environment) for target in tokens.push_targets()) == [
            ("12" * 32, "production"),
            ("cd" * 32, "production"),
        ]


def test_a_missing_or_invalid_token_is_refused(tmp_path: Path) -> None:
    client, tokens, phone, _ = _app(tmp_path)
    with client:
        unauthenticated = client.put(_PATH, json={"token": "ab" * 32, "environment": "sandbox"})
        assert unauthenticated.status_code == 401
        assert tokens.push_targets() == []
        bad = client.put(
            _PATH,
            json={"token": "zz" * 32, "environment": "sandbox"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
        )
        assert bad.status_code == 422
        short = client.put(
            _PATH,
            json={"token": "ab", "environment": "sandbox"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
        )
        assert short.status_code == 422
        staging = client.put(
            _PATH,
            json={"token": "ab" * 32, "environment": "staging"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
        )
        assert staging.status_code == 422
        odd = client.put(
            _PATH,
            json={"token": "a" * 65, "environment": "sandbox"},
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
        )
        assert odd.status_code == 422
        assert tokens.push_targets() == []


def test_apple_tokens_of_any_documented_length_are_accepted(tmp_path: Path) -> None:
    client, tokens, phone, _ = _app(tmp_path)
    with client:
        for length in (32, 100):
            stored = client.put(
                _PATH,
                json={"token": "AB" * length, "environment": "sandbox"},
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"},
            )
            assert stored.status_code == 204
            assert [target.token for target in tokens.push_targets()] == ["ab" * length]


def test_one_phone_token_belongs_to_one_row(tmp_path: Path) -> None:
    client, tokens, phone, tablet = _app(tmp_path)
    with client:
        for device in (phone, tablet):
            stored = client.put(
                _PATH,
                json={"token": "ab" * 32, "environment": "sandbox"},
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {device}"},
            )
            assert stored.status_code == 204
        assert [target.token for target in tokens.push_targets()] == ["ab" * 32]
