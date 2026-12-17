"""Format-1 diagnostic projections; the input wire type is not an export allow-list."""

import re
from typing import Final

from maxd.json_types import JsonObject
from maxd.problem_reports import (
    ConnectionEvent,
    DecodeEvent,
    HttpEvent,
    PollEvent,
    ReportBody,
    ReportEvent,
    ScreenEvent,
    StreamEvent,
    TimingEvent,
)
from maxd.providers.base import ERROR_CODES

OTHER: Final = "<other>"
_VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){0,3}", re.ASCII)
_BUILD = re.compile(r"[0-9a-f]{64}", re.ASCII)
_PARAMETER = re.compile(r"\{[^{}:/]+(?::[^{}:/]+)?\}")
_CODING_TOKEN = re.compile(r"[a-z_]{1,40}|\[[0-9]{1,5}\]", re.ASCII)


def _tokens(values: str) -> frozenset[str]:
    return frozenset(values.split())


_CODING_KEYS = _tokens("""
    actions api_version approval_id approval_mode attachments categories choices code
    content conversation_id created_at data detail engine_version error error_code features id
    items kind messages outcome permissions provider reason role run_id run_state schedules
    state status text time title title_kind type version
""")
_SCREENS = _tokens(
    "chat feed ideas goals activity schedules approvals live memory settings profile"
)
_DECODE_TYPES = _tokens("String Int Double Float Bool Array Dictionary Date")
_DETAILS = _tokens("""
    reachable unreachable unauthorized update_needed decode_failed invalid_response invalid_url
    stream_ended_early tailnet_unreachable cancelled transport_failed connected
""")
_NUMBERED_DETAIL = re.compile(r"http_[1-5][0-9]{2}|retry_[1-9][0-9]?", re.ASCII)
_URL_ERRORS = frozenset(
    f"url_{code}"
    for code in (-1000, -1001, -1002, -1003, -1004, -1005, -1006, -1009, -1011, -1200, -1202)
)


def version_value(raw: str | None) -> str:
    """Only numeric version components, never a build label, path, or source string."""
    return raw if raw is not None and _VERSION.fullmatch(raw) else OTHER


def build_value(raw: str | None) -> str:
    """Only a SHA-256 engine build or install receipt."""
    return raw if raw is not None and _BUILD.fullmatch(raw) else OTHER


def route_value(raw: str, routes: frozenset[str]) -> str:
    """Allow a real template or its MaxKit placeholder spelling, not a concrete path."""
    path = raw if raw.startswith("/") else "/" + raw
    if path in routes:
        return path
    for template in routes:
        generic = _PARAMETER.sub("{id}", template)
        if path == generic:
            return generic
    return OTHER


def _detail(raw: str) -> str:
    if raw in _DETAILS or raw in _URL_ERRORS or _NUMBERED_DETAIL.fullmatch(raw):
        return raw
    if raw.startswith("policy_") and raw.removeprefix("policy_") in ERROR_CODES:
        return raw
    return "other"


def _coding_path(raw: str) -> str:
    """Preserve only known schema names and bounded array indices, with exact separators."""
    if not raw:
        return ""
    position = 0
    for match in _CODING_TOKEN.finditer(raw):
        token = match.group()
        bracket = token.startswith("[")
        delimiter = raw[position : match.start()]
        if delimiter != ("" if position == 0 or bracket else "."):
            return OTHER
        if not bracket and token not in _CODING_KEYS:
            return OTHER
        position = match.end()
    return raw if position == len(raw) else OTHER


def _event(event: ReportEvent, routes: frozenset[str]) -> JsonObject:
    result: JsonObject = {"at": event.at.isoformat(), "kind": event.kind}
    match event:
        case HttpEvent():
            result.update(
                method=event.method,
                route=route_value(event.route, routes),
                status=event.status if 100 <= event.status <= 599 else 0,
                ms=event.ms,
                error_code=(
                    event.error_code
                    if event.error_code is None or event.error_code in ERROR_CODES
                    else "other"
                ),
                request_id=str(event.request_id) if event.request_id else None,
            )
        case PollEvent():
            result.update(
                route=route_value(event.route, routes),
                count=event.count,
                status=event.status if 100 <= event.status <= 599 else 0,
            )
        case StreamEvent():
            result.update(event=event.event, detail=_detail(event.detail))
        case ConnectionEvent():
            result.update({"from": event.previous, "to": event.to, "reason": _detail(event.reason)})
        case DecodeEvent():
            result.update(
                type=event.type if event.type in _DECODE_TYPES else OTHER,
                coding_path=_coding_path(event.coding_path),
            )
        case ScreenEvent():
            result.update(screen=event.screen if event.screen in _SCREENS else OTHER)
        case TimingEvent():
            result.update(name=event.name, ms=event.ms, message_count=event.message_count)
    return result


def project_report(body: ReportBody, routes: frozenset[str]) -> JsonObject:
    """Copy only format-1 fields; do not dump the report model or stored row."""
    return {
        "id": str(body.id),
        "created_at": body.created_at.isoformat(),
        "platform": body.platform,
        "app_version": version_value(body.app_version),
        "app_build": version_value(body.app_build),
        "os_version": version_value(body.os_version),
        "api_version": body.api_version,
        "connection": body.connection,
        "screen": body.screen if body.screen in _SCREENS else OTHER,
        "events": [_event(event, routes) for event in body.events],
        "previous_session_events": [
            _event(event, routes) for event in body.previous_session_events
        ],
    }
