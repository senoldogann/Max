"""Device-authenticated write-only intake for problem reports."""

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from maxd.api.auth import require_device_token
from maxd.problem_reports import InvalidReport, ReportSubmission, parse_report
from maxd.settings import Settings
from maxd.store.reports import ReportCapacity, ReportRateLimited, ReportStore

_MAX_BODY_BYTES = 6 * 1024 * 1024
_INVALID = "Invalid problem report."
_RATE_LIMIT = "Too many new problem reports. Try again later."
_LOG = logging.getLogger(__name__)


def _report_key(raw: str) -> UUID:
    try:
        key = UUID(raw)
    except ValueError:
        raise HTTPException(422, _INVALID) from None
    if key.version != 4:
        raise HTTPException(422, _INVALID)
    return key


async def _read_body(request: Request) -> bytearray:
    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > _MAX_BODY_BYTES:
                raise HTTPException(413, "Problem report is too large.")
            data.extend(chunk)
    except ClientDisconnect:
        raise HTTPException(400, "Problem report upload stopped.") from None
    return data


def _submit(store: ReportStore, key: UUID, device_id: int, data: bytearray) -> Response:
    try:
        report = parse_report(data)
        if report.body.id != key:
            raise InvalidReport
        result = store.submit(report, device_id, datetime.now(UTC))
    except InvalidReport:
        raise HTTPException(422, _INVALID) from None
    except ReportRateLimited:
        raise HTTPException(429, _RATE_LIMIT) from None
    except ReportCapacity as error:
        raise HTTPException(
            507,
            {"open_reports": error.open_reports, "screenshot_bytes": error.screenshot_bytes},
        ) from None
    if result == "conflict":
        return Response(status_code=409)
    if result == "created":
        _log_received(report)
    return JSONResponse({"id": str(key)}, status_code=201 if result == "created" else 200)


def _log_received(report: ReportSubmission) -> None:
    body = report.body
    _LOG.info(
        "report_received",
        extra={
            "report_id": str(body.id),
            "platform": body.platform,
            "screen": body.screen,
            "note_length": len(body.note),
            "event_count": len(body.events) + len(body.previous_session_events),
            "screenshot_bytes": len(report.screenshot or b""),
        },
    )


def register_reports(router: APIRouter, settings: Settings) -> None:
    store = ReportStore(settings.database_path, settings.data_dir / "reports")

    @router.put("/v1/reports/{id}", status_code=201)
    async def put_report(
        request: Request,
        id: str,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> Response:
        # No declared body: FastAPI would read it before dependencies.
        key = _report_key(id)
        try:
            await run_in_threadpool(store.admit, key, device_id, datetime.now(UTC))
        except ReportRateLimited:
            raise HTTPException(429, _RATE_LIMIT) from None
        return await run_in_threadpool(_submit, store, key, device_id, await _read_body(request))
