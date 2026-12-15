"""Task 658: the public API must serve only a bounded, typed diagnostic archive."""

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.types import ASGIApp
from test_reports_api import report as report_body

from maxd.api import create_app
from maxd.api.listeners import Listeners
from maxd.api.settings import RestartSignal
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

_EXPORT = "/v1/diagnostics/export"


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Max-API": "3"}


def test_paired_download_has_no_report_unless_owned(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, log_dir=tmp_path / "logs")
    mac_app = create_app(settings, None)
    app = Listeners(mac_app, cast(ASGIApp, mac_app.state.tailnet_app), settings.tailnet_port)
    devices = DeviceTokenStore(settings.database_path)
    local = _headers(devices.replace_local_token("Mac"))
    phone = _headers(devices.create_device_token("Phone"))
    key = str(uuid4())
    report = report_body() | {
        "id": key,
        "created_at": datetime.now(UTC).isoformat(),
        "note": "PRIVATE_NOTE",
        "device_model": "PRIVATE_MODEL",
    }

    mac = cast(httpx.Client, TestClient(app, base_url=f"http://127.0.0.1:{settings.port}"))
    tail = cast(httpx.Client, TestClient(app, base_url=f"http://127.0.0.1:{settings.tailnet_port}"))
    assert tail.post(_EXPORT, json={}).status_code == 401
    assert tail.post(_EXPORT, headers=phone | {"X-Max-API": "2"}, json={}).status_code == 426
    assert "diagnostics_export" in tail.get("/v1/version", headers=phone).json()["features"]
    assert tail.post(_EXPORT, headers=phone, json={"with_note": True}).status_code == 422
    plain = tail.post(_EXPORT, headers=phone, json={})
    assert plain.status_code == 200 and plain.headers["content-type"] == "application/zip"
    assert plain.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(plain.content)) as archive:
        assert set(archive.namelist()) == {"manifest.json", "engine-lines.jsonl", "errors.json"}
    assert tail.put(f"/v1/reports/{key}", headers=phone, json=report).status_code == 201
    body = {"report_id": key}
    denied = tail.post(_EXPORT, headers=local, json=body)
    assert denied.status_code == 404 and denied.json()["detail"]["code"] == "report_not_found"
    for client, headers in ((tail, phone), (mac, local)):
        exported = client.post(_EXPORT, headers=headers, json=body)
        assert exported.status_code == 200
        with ZipFile(io.BytesIO(exported.content)) as archive:
            contents = archive.read("report.json")
            assert key.encode() in contents and b"PRIVATE_" not in contents
    assert not list((tmp_path / ".diagnostic-downloads").iterdir())


def test_shutdown_and_source_size_have_typed_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path, log_dir=tmp_path / "logs")
    app = create_app(settings, None)
    headers = _headers(DeviceTokenStore(settings.database_path).replace_local_token("Mac"))
    monkeypatch.setattr("maxd.diagnostics.bundle.MAX_BUNDLE_BYTES", 128)

    client = cast(httpx.Client, TestClient(app))
    large = client.post(_EXPORT, headers=headers, json={})
    assert large.status_code == 413
    assert large.json()["detail"]["code"] == "diagnostic_export_too_large"
    restart = cast(RestartSignal, app.state.restart_signal)
    restart.attach(lambda: None)
    restart.request()
    closing = client.post(_EXPORT, headers=headers, json={})
    assert closing.status_code == 503
    assert closing.json()["detail"]["code"] == "engine_closing"
