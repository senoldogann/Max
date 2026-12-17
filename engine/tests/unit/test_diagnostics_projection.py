"""Task 658: a valid report can still carry private text in diagnostic fields."""

import base64
import json
from urllib.parse import quote
from uuid import UUID

from maxd.diagnostics.projection import project_report
from maxd.problem_reports import ReportBody

AT = "2026-12-15T05:10:00Z"
HOME = "/Users/private-person/Library/Max/secret.txt"
URL = "https://private-user:private-password@private.example/secret"
NAME = "private_person"
ROUTES = frozenset({"/v1/runs/{run_id}/events", "/v1/health"})


def _report(events: list[dict[str, object]]) -> ReportBody:
    return ReportBody.model_validate(
        {
            "id": UUID("9d678597-abfb-4dfb-9011-3a0c11af3d9b"),
            "created_at": AT,
            "note": HOME,
            "platform": "ios",
            "app_version": URL,
            "app_build": HOME,
            "os_version": URL,
            "device_model": URL,
            "api_version": 3,
            "connection": "lost",
            "screen": NAME,
            "conversation_id": URL,
            "events": events,
            "previous_session_events": events,
            "screenshot_jpeg": base64.b64encode(HOME.encode()).decode(),
        }
    )


def test_closed_projection_drops_canaries_even_in_valid_input_fields() -> None:
    report = _report(
        [
            {
                "at": AT,
                "kind": "http",
                "method": "GET",
                "route": URL,
                "status": 401,
                "ms": 10.0,
                "error_code": HOME,
            },
            {"at": AT, "kind": "poll", "route": HOME, "status": 401, "count": 5},
            {"at": AT, "kind": "stream", "event": "disconnect", "detail": HOME},
            {"at": AT, "kind": "connection", "from": "live", "to": "lost", "reason": URL},
            {"at": AT, "kind": "decode", "type": URL, "coding_path": f"items[2].{NAME}"},
            {"at": AT, "kind": "screen", "screen": NAME},
        ]
    )
    projected = project_report(report, ROUTES)
    serialized = json.dumps(projected)
    for canary in (HOME, URL, NAME):
        assert canary not in serialized
        assert quote(canary, safe="") not in serialized
        assert base64.b64encode(canary.encode()).decode() not in serialized
    assert {"note", "screenshot_jpeg", "device_model", "conversation_id"}.isdisjoint(projected)
    assert '"<other>"' in serialized


def test_known_templates_codes_and_coding_keys_survive() -> None:
    report = _report(
        [
            {
                "at": AT,
                "kind": "http",
                "method": "GET",
                "route": "v1/runs/{id}/events",
                "status": 500,
                "ms": 1.0,
                "error_code": "transient",
            },
            {"at": AT, "kind": "connection", "from": "live", "to": "lost", "reason": "unreachable"},
            {"at": AT, "kind": "stream", "event": "reconnect", "detail": "retry_3"},
            {"at": AT, "kind": "decode", "type": "String", "coding_path": "items[2].title_kind"},
            {"at": AT, "kind": "screen", "screen": "chat"},
        ]
    ).model_copy(update={"app_version": "1.2.3", "app_build": "31", "os_version": "26.1"})
    projected = project_report(report, ROUTES)
    assert projected["app_version"] == "1.2.3"
    assert projected["app_build"] == "31"
    assert projected["os_version"] == "26.1"
    rendered = json.dumps(projected["events"])
    for kept in (
        "/v1/runs/{id}/events",
        "transient",
        "unreachable",
        "retry_3",
        "String",
        "items[2].title_kind",
        "chat",
    ):
        assert kept in rendered


def test_chat_open_timing_event_is_projected_with_its_closed_fields() -> None:
    """Task 838: the exported report keeps a ``timing`` event's three typed fields.

    Found by basedpyright on the queue merge: the projection's ``match`` had
    no case for ``TimingEvent``, so the event was neither projected nor typed.
    """
    report = _report(
        [{"at": AT, "kind": "timing", "name": "chat_open", "ms": 180.5, "message_count": 42}]
    )
    events = project_report(report, ROUTES)["events"]
    assert events == [
        {
            "at": "2026-12-15T05:10:00+00:00",
            "kind": "timing",
            "name": "chat_open",
            "ms": 180.5,
            "message_count": 42,
        }
    ]
