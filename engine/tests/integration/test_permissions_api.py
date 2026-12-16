"""The existing device guard protects a read-only permission report."""

from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


def _client(tmp_path: Path) -> tuple[httpx.Client, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    return cast(httpx.Client, TestClient(app)), {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {token}",
    }


def test_permissions_route_requires_a_device_token(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    with client:
        assert client.get("/v1/permissions").status_code == 401
        assert "esc_stop" not in client.get("/v1/health").json()


def test_permissions_returns_501_outside_macos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.platform", "linux")
    client, headers = _client(tmp_path)
    with client:
        result = client.get("/v1/permissions", headers=headers)
        assert result.status_code == 501
        assert result.json()["detail"] == "Mac permissions are only available on macOS."


def test_permissions_serializes_the_engine_grants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from maxd.desktop.permissions import permission_report

    monkeypatch.setattr(
        "maxd.api.permissions.read_permissions",
        lambda: permission_report(
            True, False, "not_asked", "granted", "granted", "denied", contacts="denied"
        ),
    )
    client, headers = _client(tmp_path)
    with client:
        response = client.get("/v1/permissions", headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "accessibility": "granted",
            "screen_recording": "denied",
            "automation": [{"bundle_id": "com.apple.MobileSMS", "status": "denied"}],
            "calendar": "not_asked",
            "reminders": "granted",
            "full_disk_access": "granted",
            "contacts": "denied",
            "esc_stop": "unavailable",
        }


def test_permission_request_is_local_only_and_asks_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 440: setup on the Mac asks; a paired phone cannot prompt."""
    from maxd.desktop.permissions import permission_report
    from maxd.store.local_token import ensure_local_token

    asked: list[tuple[str, str | None]] = []

    def fake_request_permission(kind: str, bundle_id: str | None = None) -> None:
        asked.append((kind, bundle_id))

    monkeypatch.setattr("maxd.api.permissions.ask_for_permission", fake_request_permission)
    monkeypatch.setattr(
        "maxd.api.permissions.read_permissions",
        lambda: permission_report(True, True, "granted", "not_asked"),
    )
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    paired = DeviceTokenStore(settings.database_path).create_device_token("phone")
    local = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local_token = local.read_text(encoding="utf-8").strip()
    with cast(httpx.Client, TestClient(app)) as client:
        phone = client.post(
            "/v1/permissions/request",
            json={"kind": "calendar"},
            headers={"X-Max-API": "3", "Authorization": f"Bearer {paired}"},
        )
        assert phone.status_code == 403
        assert asked == []
        result = client.post(
            "/v1/permissions/request",
            json={"kind": "calendar"},
            headers={"X-Max-API": "3", "Authorization": f"Bearer {local_token}"},
        )
        assert result.status_code == 200
        assert result.json()["calendar"] == "granted"
        assert asked == [("calendar", None)]


def test_permission_request_accepts_every_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 857: setup can ask for each grant, not only Calendar."""
    from maxd.desktop.permissions import permission_report
    from maxd.store.local_token import ensure_local_token

    asked: list[tuple[str, str | None]] = []

    def fake_request_permission(kind: str, bundle_id: str | None = None) -> None:
        asked.append((kind, bundle_id))

    monkeypatch.setattr("maxd.api.permissions.ask_for_permission", fake_request_permission)
    monkeypatch.setattr(
        "maxd.api.permissions.read_permissions",
        lambda: permission_report(True, True, "granted", "granted"),
    )
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    local_path = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local = local_path.read_text().strip()
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {local}"}
    kinds = [
        "accessibility",
        "screen_recording",
        "input_monitoring",
        "contacts",
        "calendar",
        "reminders",
        "automation",
    ]
    with cast(httpx.Client, TestClient(app)) as client:
        for kind in kinds:
            result = client.post("/v1/permissions/request", json={"kind": kind}, headers=headers)
            assert result.status_code == 200, kind
        named = client.post(
            "/v1/permissions/request",
            json={"kind": "automation", "bundle_id": "com.apple.Safari"},
            headers=headers,
        )
        assert named.status_code == 200
        # A bundle id names an Automation target; it means nothing
        # for another kind, and a malformed one names no app.
        for body in (
            {"kind": "calendar", "bundle_id": "com.apple.Safari"},
            {"kind": "automation", "bundle_id": "not a bundle id"},
            {"kind": "microphone"},
        ):
            refused = client.post("/v1/permissions/request", json=body, headers=headers)
            assert refused.status_code == 422, body
    assert asked == [(kind, None) for kind in kinds] + [("automation", "com.apple.Safari")]
