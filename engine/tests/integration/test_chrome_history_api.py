"""Chrome history consent, import and delete routes (tasks 678, 680)."""

import io
import json
import os
import sqlite3
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import chrome_history as chrome_history_api
from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token

_API = {"X-Max-API": "3"}
_STATUS = "/v1/privacy/chrome-history"


def _app(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str], dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    client = cast(httpx.Client, TestClient(create_app(settings, None)))
    store = DeviceTokenStore(settings.database_path)
    local = ensure_local_token(store, tmp_path).read_text().strip()
    paired = store.create_device_token("phone")
    return (
        client,
        settings,
        {**_API, "Authorization": f"Bearer {local}"},
        {**_API, "Authorization": f"Bearer {paired}"},
    )


def _chrome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake Chrome dir: no Default History, one listed profile with rows."""
    source = tmp_path / "chrome"
    profile = source / "Profile 1"
    profile.mkdir(parents=True)
    (source / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Profile 1": {"name": "Person 1"}}}}),
        encoding="utf-8",
    )
    visited = datetime.now(UTC) - timedelta(days=1)
    chrome_time = int((visited - datetime(1601, 1, 1, tzinfo=UTC)).total_seconds() * 1_000_000)
    with sqlite3.connect(profile / "History") as connection:
        connection.execute(
            "create table urls (url text, title text, visit_count integer, last_visit_time integer)"
        )
        connection.executemany(
            "insert into urls values (?, ?, ?, ?)",
            [
                ("https://example.com/a?secret=1", "canary-title-678", 2, chrome_time),
                ("chrome://settings", "Settings", 1, chrome_time),
            ],
        )
    monkeypatch.setattr(chrome_history_api, "CHROME_USER_DATA_DIR", source)
    return source


def test_consent_is_off_by_default_and_import_refuses_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _settings, local, _paired = _app(tmp_path)
    _chrome(tmp_path, monkeypatch)
    with client:
        status = client.get(_STATUS, headers=local)
        assert status.json() == {"consent": False, "imported_count": 0, "imported_at": None}
        refused = client.post(f"{_STATUS}/import", headers=local)
        assert refused.status_code == 403, refused.text
        assert refused.json()["detail"]["code"] == "history_consent_missing"
        assert client.get(_STATUS, headers=local).json()["imported_count"] == 0


def test_consent_persists_import_reports_counts_and_turning_off_keeps_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _settings, local, _paired = _app(tmp_path)
    _chrome(tmp_path, monkeypatch)
    with client:
        on = client.put(f"{_STATUS}/consent", headers=local, json={"enabled": True})
        assert on.json()["consent"] is True
        report = client.post(f"{_STATUS}/import", headers=local)
        assert report.status_code == 200, report.text
        body = report.json()
        assert (body["imported"], body["skipped_non_web"]) == (1, 1)
        assert "canary-title-678" not in report.text and "example.com" not in report.text
        status = client.get(_STATUS, headers=local).json()
        assert status["consent"] is True and status["imported_count"] == 1
        assert status["imported_at"] == body["imported_at"]
        off = client.put(f"{_STATUS}/consent", headers=local, json={"enabled": False})
        # Deletion is task 680: turning the tick off keeps the snapshot.
        assert off.json() == {**status, "consent": False}


def test_only_the_local_device_changes_consent_or_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _settings, _local, paired = _app(tmp_path)
    _chrome(tmp_path, monkeypatch)
    with client:
        assert client.get(_STATUS, headers=paired).status_code == 200
        put = client.put(f"{_STATUS}/consent", headers=paired, json={"enabled": True})
        post = client.post(f"{_STATUS}/import", headers=paired)
        assert (put.status_code, post.status_code) == (403, 403)


def test_import_refuses_while_chrome_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _settings, local, _paired = _app(tmp_path)
    source = _chrome(tmp_path, monkeypatch)
    (source / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")
    with client:
        client.put(f"{_STATUS}/consent", headers=local, json={"enabled": True})
        refused = client.post(f"{_STATUS}/import", headers=local)
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "chrome_running"


def test_delete_removes_rows_turns_tick_off_and_export_holds_rows_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _settings, local, paired = _app(tmp_path)
    _chrome(tmp_path, monkeypatch)
    with client:
        client.put(f"{_STATUS}/consent", headers=local, json={"enabled": True})
        client.post(f"{_STATUS}/import", headers=local)
        exported = client.get("/v1/privacy/export", headers=paired)
        assert exported.status_code == 200, exported.text
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            rows = json.loads(archive.read("chrome-history.json"))
        assert [row["url"] for row in rows] == ["https://example.com/a"]
        assert rows[0]["title"] == "canary-title-678"
        # Any active device may delete, as it may export; the tick goes
        # off too, so a later import refuses until a fresh tick.
        deleted = client.delete(_STATUS, headers=paired)
        assert deleted.json() == {"consent": False, "imported_count": 0, "imported_at": None}
        refused = client.post(f"{_STATUS}/import", headers=local)
        assert refused.status_code == 403, refused.text


def test_erase_removes_the_imported_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _settings, local, _paired = _app(tmp_path)
    _chrome(tmp_path, monkeypatch)
    with client:
        client.put(f"{_STATUS}/consent", headers=local, json={"enabled": True})
        client.post(f"{_STATUS}/import", headers=local)
        erased = client.post("/v1/privacy/erase", headers=local, json={"confirm": "erase"})
        assert erased.status_code == 200, erased.text
        status = client.get(_STATUS, headers=local).json()
        assert status == {"consent": False, "imported_count": 0, "imported_at": None}
