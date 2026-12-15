"""Authenticated entry point for the format-1 diagnostic archive."""

import logging
import os
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, cast

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import UUID4, BaseModel, ConfigDict, ValidationError

from maxd import __version__
from maxd.api.auth import API_VERSION, require_api_version, require_device
from maxd.api.diagnostic_reports import DiagnosticsListener, select_diagnostic_report
from maxd.api.parts import EngineParts
from maxd.build import ENGINE_BUILD_FILE
from maxd.diagnostics.bundle import BundleIdentity, build_bundle
from maxd.diagnostics.current import sink
from maxd.diagnostics.sources import DiagnosticsSourceError, SourceTooLarge, open_sources
from maxd.diagnostics.transfer import DiagnosticsTransfers
from maxd.engine_closing import EngineClosing
from maxd.settings import Settings
from maxd.store.migrations import MIGRATIONS
from maxd.store.reports import ReportStore
from maxd.store.tokens import Device
from maxd.tool_step_targets import TOOL_STEP_TOOLS

_LOG = logging.getLogger(__name__)
_ROUTE = "/v1/diagnostics/export"
_BUILTIN_TOOLS = frozenset(TOOL_STEP_TOOLS)


class DiagnosticExportBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=64)

    report_id: UUID4 | None = None
    app_version: str | None = None
    os_version: str | None = None


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={"code": code}, headers={"cache-control": "no-store"})


def _read_build_stamp(path: Path) -> str | None:
    try:
        fd = os.open(
            path,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
        )
        try:
            status = os.fstat(fd)
            if not stat.S_ISREG(status.st_mode) or not 1 <= status.st_size <= 128:
                return None
            raw = os.read(fd, 129)
            return raw.decode("ascii").strip() if len(raw) == status.st_size else None
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        return None  # The manifest uses its unknown token for an unavailable receipt.


def _schema(path: Path) -> int:
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as conn:
        return cast(int, conn.execute("PRAGMA user_version").fetchone()[0])


@dataclass(frozen=True, slots=True)
class _ExportService:
    settings: Settings
    parts: EngineParts
    route_source: FastAPI
    reports: ReportStore

    def require_active(self, device: Device) -> None:
        try:
            self.parts.launcher.refuse_when_closing()
        except EngineClosing:
            raise _error(503, "engine_closing") from None
        if not self.parts.token_store.active(device.id):
            raise _error(401, "diagnostic_device_unavailable")

    def build(
        self, body: DiagnosticExportBody, device: Device, listener: DiagnosticsListener
    ) -> bytes:
        try:
            self.require_active(device)
            data = self._assemble(body, device, listener)
            self.require_active(device)
            return data
        except SourceTooLarge:
            raise _error(413, "diagnostic_export_too_large") from None
        except (DiagnosticsSourceError, OSError, sqlite3.Error, ValidationError) as error:
            _LOG.warning("diagnostics_export_failed", extra={"error_type": type(error).__name__})
            raise _error(503, "diagnostics_unavailable") from None

    def _assemble(
        self, body: DiagnosticExportBody, device: Device, listener: DiagnosticsListener
    ) -> bytes:
        report = None
        if body.report_id is not None:
            report = select_diagnostic_report(self.reports, body.report_id, device, listener)
            if report is None:
                raise _error(404, "report_not_found")
        writer = sink()
        identity = BundleIdentity(
            __version__,
            _read_build_stamp(ENGINE_BUILD_FILE),
            _read_build_stamp(self.settings.data_dir / "engine" / ".max-version"),
            API_VERSION,
            len(MIGRATIONS),
            _schema(self.settings.database_path),
            writer.failed_writes if writer else 0,
            writer.unbuilt_lines if writer else 0,
            True,
            body.app_version,
            body.os_version,
        )
        # The app's schema supplies registered templates, never a request's raw URL.
        routes = frozenset(cast(dict[str, object], self.route_source.openapi()["paths"]))
        snapshot = writer.open_snapshot() if writer else open_sources(self.settings.log_dir)
        with snapshot as files:
            return build_bundle(files, datetime.now(UTC), identity, report, routes, _BUILTIN_TOOLS)


def _register(
    app: FastAPI,
    listener: DiagnosticsListener,
    service: _ExportService,
    transfers: DiagnosticsTransfers,
) -> None:
    @app.post(
        _ROUTE,
        dependencies=[Depends(require_device), Depends(require_api_version)],
        response_class=Response,
        responses={
            200: {"description": "One private diagnostic ZIP.", "content": {"application/zip": {}}},
            404: {"description": "No report available to this device."},
            409: {"description": "A diagnostic download is already in progress."},
            413: {"description": "The archive or a source exceeded its size limit."},
            503: {"description": "The engine is closing or diagnostics are unavailable."},
        },
    )
    def export_diagnostics(
        body: DiagnosticExportBody, device: Annotated[Device, Depends(require_device)]
    ) -> Response:
        return transfers.checked_response(
            lambda: service.build(body, device, listener), lambda: service.require_active(device)
        )


def register_diagnostic_export(
    mac: FastAPI, tailnet: FastAPI, settings: Settings, parts: EngineParts
) -> None:
    reports = ReportStore(settings.database_path, settings.data_dir / "reports")
    service = _ExportService(settings, parts, mac, reports)
    transfers = DiagnosticsTransfers(settings.data_dir)
    _register(mac, "mac", service, transfers)
    _register(tailnet, "tailnet", service, transfers)
