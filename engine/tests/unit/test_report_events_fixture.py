"""The shared report-event fixture: one JSON file both sides parse.

The Swift diagnostics tests decode the same file into `ReportEvent`, so
the client's event shape and the engine's cannot drift apart.
"""

import json
from pathlib import Path
from uuid import uuid4

from maxd.problem_reports import parse_report

FIXTURE = Path(__file__).parent.parent / "fixtures" / "report-events.json"


def test_shared_fixture_parses_as_report_events() -> None:
    events = json.loads(FIXTURE.read_text())
    assert [event["kind"] for event in events] == [
        "http",
        "stream",
        "connection",
        "decode",
        "screen",
        "poll",
    ]
    body = {
        "id": str(uuid4()),
        "created_at": "2026-12-10T20:00:10Z",
        "note": "fixture",
        "platform": "macos",
        "app_version": "0.1.0",
        "app_build": "17",
        "os_version": "26.0",
        "device_model": "Mac",
        "api_version": 2,
        "connection": "lost",
        "screen": "chat",
        "conversation_id": None,
        "events": events,
        "previous_session_events": events,
        "screenshot_jpeg": None,
    }
    report = parse_report(bytearray(json.dumps(body).encode()))
    assert len(report.body.events) == len(events)
    assert len(report.body.previous_session_events) == len(events)
