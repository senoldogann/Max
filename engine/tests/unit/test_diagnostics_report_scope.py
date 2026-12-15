"""Task 658: the store bounds named diagnostic reports before projection."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from maxd.json_types import JsonObject
from maxd.problem_reports import parse_report
from maxd.store import DeviceTokenStore
from maxd.store.reports import ReportStore

NOW = datetime(2026, 12, 15, 5, tzinfo=UTC)


def test_device_scope_filters_rows_and_the_local_scope_is_separate(tmp_path: Path) -> None:
    db_path = tmp_path / "maxd.sqlite3"
    tokens = DeviceTokenStore(db_path)
    tokens.initialize()
    submitter = tokens.lookup(tokens.create_device_token("Phone one"))
    other = tokens.lookup(tokens.create_device_token("Phone two"))
    assert submitter is not None and other is not None
    store = ReportStore(db_path, tmp_path / "reports")
    key = uuid4()
    body: JsonObject = {
        "id": str(key),
        "created_at": NOW.isoformat(),
        "note": "PRIVATE_NOTE",
        "platform": "ios",
        "app_version": "1.0",
        "app_build": "31",
        "os_version": "26.1",
        "device_model": "PRIVATE_MODEL",
        "api_version": 3,
        "connection": "live",
        "screen": "settings",
        "conversation_id": "PRIVATE_CONVERSATION",
        "events": [],
        "previous_session_events": [],
    }
    assert store.submit(parse_report(bytearray(json.dumps(body).encode())), submitter.id, NOW) == (
        "created"
    )
    assert store.for_device_diagnostics(key, other.id) is None
    assert store.for_device_diagnostics(uuid4(), submitter.id) is None
    report = store.for_device_diagnostics(key, submitter.id)
    assert report is not None and report.id == key
    assert report.conversation_id is None and report.screenshot_jpeg is None
    assert "PRIVATE_" not in report.model_dump_json()
    assert store.for_local_diagnostics(key) == report
    original = store.show(key)
    assert original is not None and "PRIVATE_NOTE" in original.body_json
