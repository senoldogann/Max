"""Task 966: a retried pre-metrics report keeps its old body digest."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.problem_reports import ReportBody, ReportSubmission, parse_report
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.reports import ReportStore


def _body() -> dict[str, object]:
    return {
        "id": str(uuid4()),
        "created_at": "2026-12-10T20:00:00Z",
        "note": "Synthetic legacy report",
        "platform": "macos",
        "app_version": "0.1.0",
        "app_build": "17",
        "os_version": "26.0",
        "device_model": "Mac",
        "api_version": 3,
        "connection": "offline",
        "screen": "chat",
        "events": [],
        "previous_session_events": [],
    }


def _digest(body: dict[str, object], *, null_metrics: bool) -> str:
    dumped = ReportBody.model_validate_json(json.dumps(body)).model_dump(mode="json", by_alias=True)
    if not null_metrics:
        dumped.pop("app_metrics", None)
    canonical = json.dumps(dumped, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _seed(
    tmp_path: Path, body: dict[str, object], digest: str
) -> tuple[TestClient, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    tokens = DeviceTokenStore(settings.database_path)
    local = tokens.replace_local_token("local")
    device_id = tokens.device_id(local)
    assert device_id is not None
    store = ReportStore(settings.database_path, settings.data_dir / "reports")
    submission = ReportSubmission(ReportBody.model_validate_json(json.dumps(body)), digest, None)
    assert store.submit(submission, device_id, datetime.now(UTC)) == "created"
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {local}"}
    return TestClient(app), headers


def _metric() -> dict[str, object]:
    return {
        "kind": "metric",
        "period_start": "2026-12-10T19:00:00Z",
        "period_end": "2026-12-10T20:00:00Z",
    }


def test_no_metrics_parse_matches_pre_metrics_digest() -> None:
    body = _body()
    parsed = parse_report(bytearray(json.dumps(body).encode()))
    assert parsed.body.app_metrics is None
    assert parsed.body_sha256 == _digest(body, null_metrics=False)


def test_legacy_retry_replays_but_changed_content_or_metrics_conflicts(tmp_path: Path) -> None:
    body = _body()
    client, headers = _seed(tmp_path, body, _digest(body, null_metrics=False))
    url = f"/v1/reports/{body['id']}"
    with client:
        assert client.put(url, headers=headers, json=body).status_code == 200
        assert client.put(url, headers=headers, json=body | {"note": "Changed"}).status_code == 409
        assert (
            client.put(url, headers=headers, json=body | {"app_metrics": [_metric()]}).status_code
            == 409
        )


def test_null_metrics_stored_digest_is_accepted_only_without_metrics(tmp_path: Path) -> None:
    body = _body()
    client, headers = _seed(tmp_path, body, _digest(body, null_metrics=True))
    url = f"/v1/reports/{body['id']}"
    with client:
        assert client.put(url, headers=headers, json=body).status_code == 200
        assert (
            client.put(url, headers=headers, json=body | {"app_metrics": [_metric()]}).status_code
            == 409
        )
