"""The report member: typed row fields, and every body string through a pattern.

``report.json`` is built from the report's own body plus a named set of row
fields, never from ``ReportRow.as_json``: that copy carries the screenshot's
absolute path and any text the owner or support wrote. The note and
``closed_by`` are the two free-text fields, and both leave only with
``--with-note``.

Every other string goes through one pattern per field, from
:mod:`maxd.diagnostics.manifest`; a value that does not match becomes
``<other>``, so the report body cannot carry a path, a URL or a host name even
from an app build that sends one.
"""

import json

from maxd.diagnostics.manifest import (
    app_build,
    coding_path,
    conversation_id,
    device_model,
    identifier,
    os_version,
    route,
    screen,
    token,
    type_name,
    version,
)
from maxd.problem_reports import (
    ConnectionEvent,
    DecodeEvent,
    HttpEvent,
    PollEvent,
    ReportBody,
    ReportEvent,
    ScreenEvent,
    StreamEvent,
)
from maxd.store.reports import ReportRow


def _http(payload: dict[str, object], event: HttpEvent) -> dict[str, object]:
    payload["route"] = route(event.route)
    if event.error_code is not None:
        payload["error_code"] = token(event.error_code)
    return payload


def event_view(event: ReportEvent) -> dict[str, object]:
    """One event with its free-text fields typed, and no other field added."""
    payload = event.model_dump(mode="json", by_alias=True)
    match event:
        case HttpEvent():
            return _http(payload, event)
        case StreamEvent():
            payload["detail"] = token(event.detail)
        case ConnectionEvent():
            payload["reason"] = token(event.reason)
        case DecodeEvent():
            payload["type"] = type_name(event.type)
            payload["coding_path"] = coding_path(event.coding_path)
        case PollEvent():
            payload["route"] = route(event.route)
        case ScreenEvent():
            payload["screen"] = screen(event.screen)
    return payload


def body_view(body: ReportBody, with_note: bool) -> dict[str, object]:
    """The report body as it leaves the Mac, its note left out unless asked for."""
    view = body.model_dump(mode="json", by_alias=True, exclude={"screenshot_jpeg"})
    view |= {
        "id": identifier(str(body.id)),
        "app_version": version(body.app_version),
        "app_build": app_build(body.app_build),
        "os_version": os_version(body.os_version),
        "device_model": device_model(body.device_model),
        "screen": screen(body.screen),
        "conversation_id": (
            conversation_id(body.conversation_id) if body.conversation_id is not None else None
        ),
        "events": [event_view(event) for event in body.events],
        "previous_session_events": [event_view(event) for event in body.previous_session_events],
    }
    if not with_note:
        view.pop("note", None)
    return view


def report_member(row: ReportRow, with_note: bool) -> bytes:
    """The report as one JSON member: the typed body plus the typed row fields."""
    body = ReportBody.model_validate_json(row.body_json)
    payload = body_view(body, with_note)
    payload |= {
        "status": row.status,
        "received_at": row.received_at,
        "closed_at": row.closed_at,
        "has_screenshot": row.has_screenshot,
        "body_sha256": row.body_sha256,
    }
    if with_note and row.closed_by is not None:
        payload["closed_by"] = row.closed_by
    return (json.dumps(payload, indent=2) + "\n").encode()
