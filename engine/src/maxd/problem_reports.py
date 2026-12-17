"""Typed input and bounded, canonical encoding for a submitted problem report."""

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import UUID4, AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

MAX_SCREENSHOT_BYTES = 4 * 1024 * 1024
MAX_EVENT_BYTES = 64 * 1024
type Platform = Literal["ios", "macos"]
type Connection = Literal["live", "lost", "stale_token", "unavailable", "offline", "needs_update"]
type Screen = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.]{0,63}$")]
type Short = Annotated[str, Field(min_length=1, max_length=64)]
type HTTPMethod = Literal[
    "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"
]
type ReportRoute = Annotated[str, Field(max_length=200)]


_UTC_WIRE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|\+00:00)"
)


def _require_timestamp(value: object) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and _UTC_WIRE.fullmatch(value):
        return datetime.fromisoformat(value)
    raise ValueError("ISO 8601 UTC timestamp required")


def _utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta():
        raise ValueError("UTC timestamp required")
    return value


type UTCStamp = Annotated[datetime, BeforeValidator(_require_timestamp), AfterValidator(_utc)]


class _Wire(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class _Event(_Wire):
    at: UTCStamp


class HttpEvent(_Event):
    kind: Literal["http"]
    method: HTTPMethod
    route: ReportRoute
    status: int
    ms: Annotated[float, Field(ge=0)]
    error_code: Annotated[str, Field(max_length=64)] | None = None
    request_id: UUID4 | None = None


class StreamEvent(_Event):
    kind: Literal["stream"]
    event: Literal["connect", "disconnect", "reconnect", "decode_failure"]
    detail: Annotated[str, Field(max_length=200)]


class ConnectionEvent(_Event):
    kind: Literal["connection"]
    previous: Connection = Field(alias="from")
    to: Connection
    reason: Annotated[str, Field(max_length=200)]


class DecodeEvent(_Event):
    kind: Literal["decode"]
    type: Annotated[str, Field(max_length=100)]
    coding_path: Annotated[str, Field(max_length=300)]


class ScreenEvent(_Event):
    kind: Literal["screen"]
    screen: Screen


class PollEvent(_Event):
    kind: Literal["poll"]
    route: ReportRoute
    status: int
    count: Annotated[int, Field(ge=1)]


class TimingEvent(_Event):
    kind: Literal["timing"]
    name: Literal["chat_open"]
    ms: Annotated[float, Field(ge=0)]
    message_count: Annotated[int, Field(ge=0)]


type ReportEvent = Annotated[
    HttpEvent | StreamEvent | ConnectionEvent | DecodeEvent | ScreenEvent | PollEvent | TimingEvent,
    Field(discriminator="kind"),
]


class MetricAppMetric(_Wire):
    kind: Literal["metric"]
    period_start: UTCStamp
    period_end: UTCStamp
    launch_ms_mean: Annotated[float, Field(ge=0)] | None = None
    hang_ms_total: Annotated[float, Field(ge=0)] | None = None
    cpu_s: Annotated[float, Field(ge=0)] | None = None
    peak_memory_mb: Annotated[float, Field(ge=0)] | None = None
    crash_count: Annotated[int, Field(ge=0)] | None = None
    hang_count: Annotated[int, Field(ge=0)] | None = None
    cpu_exception_count: Annotated[int, Field(ge=0)] | None = None
    disk_write_exception_count: Annotated[int, Field(ge=0)] | None = None


class DiagnosticAppMetric(_Wire):
    kind: Literal["diagnostic"]
    at: UTCStamp
    diagnostic: Literal["crash", "hang", "cpu_exception", "disk_write_exception", "app_launch"]
    exception_type: Annotated[str, Field(max_length=200)] | None = None
    exception_code: Annotated[str, Field(max_length=200)] | None = None
    signal: Annotated[str, Field(max_length=200)] | None = None
    termination_reason: Annotated[str, Field(max_length=200)] | None = None


type AppMetric = Annotated[MetricAppMetric | DiagnosticAppMetric, Field(discriminator="kind")]


class ReportBody(_Wire):
    id: UUID4
    created_at: UTCStamp
    note: Annotated[str, Field(min_length=1, max_length=4000)]
    platform: Platform
    app_version: Short
    app_build: Short
    os_version: Short
    device_model: Short
    api_version: Annotated[int, Field(ge=1)]
    connection: Connection
    screen: Screen
    conversation_id: Short | None = None
    events: Annotated[list[ReportEvent], Field(max_length=200)]
    previous_session_events: Annotated[list[ReportEvent], Field(max_length=200)]
    screenshot_jpeg: str | None = None
    app_metrics: Annotated[list[AppMetric], Field(max_length=7)] | None = None


class InvalidReport(ValueError):
    """The input did not match the report contract."""


@dataclass(frozen=True, slots=True)
class ReportSubmission:
    body: ReportBody
    body_sha256: str
    screenshot: bytes | None


def _screenshot(value: str | None) -> bytes | None:
    if value is None:
        return None
    if len(value) > (MAX_SCREENSHOT_BYTES + 2) // 3 * 4:
        raise InvalidReport
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise InvalidReport from None
    if len(data) > MAX_SCREENSHOT_BYTES or not data.startswith(b"\xff\xd8\xff"):
        raise InvalidReport
    return data


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InvalidReport
    return result


def report_body_sha256(body: ReportBody, *, include_empty_metrics: bool = False) -> str:
    """Hash validated fields, including default nulls and any screenshot.

    A body without app_metrics omits the key so pre-metrics rows keep their
    digest; #1153 briefly hashed it as null and that alternate is only used
    for replay compatibility.
    """
    dumped: dict[str, object] = body.model_dump(mode="json", by_alias=True)
    if body.app_metrics is None and not include_empty_metrics:
        dumped.pop("app_metrics", None)
    canonical = json.dumps(dumped, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def parse_report(data: bytearray) -> ReportSubmission:
    try:
        body = ReportBody.model_validate_json(data)
        # Do not let parsers disagree on duplicated keys.
        _ = json.loads(data, object_pairs_hook=_unique_keys)
        dumped: dict[str, object] = body.model_dump(mode="json", by_alias=True)
        events = {key: dumped[key] for key in ("events", "previous_session_events")}
        event_bytes = json.dumps(events, ensure_ascii=False, separators=(",", ":")).encode()
        if len(event_bytes) > MAX_EVENT_BYTES:
            raise InvalidReport
        body_sha256 = report_body_sha256(body)
    except (ValueError, RecursionError):
        raise InvalidReport from None
    return ReportSubmission(body, body_sha256, _screenshot(body.screenshot_jpeg))
