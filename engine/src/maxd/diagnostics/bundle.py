"""Assemble format-1 diagnostics from bounded, already-scoped inputs."""

import io
import json
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast
from zipfile import ZipFile, ZipInfo

from maxd.diagnostics.log_projection import project_sink_line
from maxd.diagnostics.projection import build_value, project_report, version_value
from maxd.diagnostics.sources import SourceFile, SourceTooLarge
from maxd.json_types import JsonObject, JsonValue
from maxd.problem_reports import HttpEvent, ReportBody

MAX_BUNDLE_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class BundleIdentity:
    engine_version: str
    build_id: str | None
    install_receipt: str | None
    api_version: int
    engine_schema: int
    db_schema: int | None
    failed_writes: int
    unbuilt_lines: int
    engine_reachable: bool
    app_version: str | None
    os_version: str | None


@dataclass(frozen=True, slots=True)
class _Selection:
    start: datetime
    end: datetime
    requests: frozenset[str] | None

    def matches_request(self, row: JsonObject) -> bool:
        request = row.get("request_id")
        return self.requests is not None and isinstance(request, str) and request in self.requests

    def includes(self, row: JsonObject, at: datetime, runs: set[str]) -> bool:
        run = row.get("run_id")
        return at <= self.end and (
            self.matches_request(row) or (isinstance(run, str) and run in runs)
        )


def _selection(now: datetime, report: ReportBody | None) -> _Selection:
    if report is None:
        return _Selection(now - timedelta(hours=1), now, None)
    end = min(report.created_at, now)
    events = [
        event for event in (*report.events, *report.previous_session_events) if event.at <= end
    ]
    return _Selection(
        min((event.at for event in events), default=end),
        end,
        frozenset(
            str(event.request_id)
            for event in events
            if isinstance(event, HttpEvent) and event.request_id is not None
        ),
    )


def _unique_fields(pairs: list[tuple[str, JsonValue]]) -> JsonObject:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate diagnostic field.")
    return result


@dataclass(frozen=True, slots=True)
class _Rows:
    files: tuple[SourceFile, ...]
    routes: frozenset[str]
    tools: frozenset[str]

    def read(self) -> Iterator[JsonObject | None]:
        for source in self.files:
            for line in source.lines():
                yield self.project(line)

    def project(self, line: bytes) -> JsonObject | None:
        if not line.endswith(b"\n"):
            return None
        try:
            value = cast(JsonValue, json.loads(line, object_pairs_hook=_unique_fields))
            return (
                project_sink_line(value, self.routes, self.tools)
                if isinstance(value, dict)
                else None
            )
        except (ValueError, RecursionError):
            return None


def _time(row: JsonObject) -> datetime:
    return datetime.fromisoformat(cast(str, row["at"]))


def _json(value: JsonValue) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


class _Collected:
    def __init__(self) -> None:
        self.earliest: datetime | None = None
        self.latest: datetime | None = None
        self.invalid = 0
        self.first_selected: datetime | None = None
        self.lines = io.BytesIO()
        self.errors = deque[JsonObject](maxlen=50)

    def see(self, at: datetime) -> None:
        self.earliest = at if self.earliest is None else min(self.earliest, at)
        self.latest = at if self.latest is None else max(self.latest, at)

    def add(self, row: JsonObject, at: datetime) -> None:
        encoded = _json(row) + b"\n"
        if self.lines.tell() + len(encoded) > MAX_BUNDLE_BYTES:
            raise SourceTooLarge("The diagnostic bundle exceeds the size limit.")
        self.lines.write(encoded)
        self.first_selected = at if self.first_selected is None else min(self.first_selected, at)
        if isinstance(code := row.get("code"), str):
            self.errors.append({"at": row["at"], "code": code})


def _collect(rows: _Rows, selection: _Selection) -> _Collected:
    output = _Collected()
    runs: set[str] = set()
    for row in rows.read():
        if row is None:
            output.invalid += 1
            continue
        at = _time(row)
        output.see(at)
        if selection.requests is None:
            if selection.start <= at <= selection.end:
                output.add(row, at)
        elif (
            at <= selection.end
            and selection.matches_request(row)
            and row["kind"] in {"run_admitted", "gate_decision"}
            and isinstance(run := row.get("run_id"), str)
        ):
            runs.add(run)
    if selection.requests:
        for row in rows.read():
            if row is not None and selection.includes(row, at := _time(row), runs):
                output.add(row, at)
    return output


def _manifest(
    now: datetime,
    identity: BundleIdentity,
    report: ReportBody | None,
    selection: _Selection,
    collected: _Collected,
) -> JsonObject:
    receipt = build_value(identity.install_receipt)
    # A phone records HTTP completion after engine admission of the same request.
    first = collected.first_selected
    start = min(selection.start, first) if first is not None else selection.start
    return {
        "format": 1,
        "created_at": now.isoformat(),
        "engine_version": version_value(identity.engine_version),
        "app_version": version_value(report.app_version if report else identity.app_version),
        "os_version": version_value(report.os_version if report else identity.os_version),
        "build_id": build_value(identity.build_id),
        "install_receipt": receipt,
        "installed_version": receipt,
        "api_version": identity.api_version,
        "engine_schema": identity.engine_schema,
        "db_schema": identity.db_schema,
        "health": {"ok": identity.engine_reachable},
        "engine_reachable": identity.engine_reachable,
        "report_id": str(report.id) if report else None,
        "selection": {
            "kind": "report" if report else "last_hour",
            "from": start.isoformat(),
            "to": selection.end.isoformat(),
        },
        "sink": {
            "earliest_at": collected.earliest.isoformat() if collected.earliest else None,
            "last_at": collected.latest.isoformat() if collected.latest else None,
            "write_failures": identity.failed_writes,
            "unbuilt_lines": identity.unbuilt_lines,
            "invalid_lines": collected.invalid,
        },
    }


def build_bundle(
    files: tuple[SourceFile, ...],
    now: datetime,
    identity: BundleIdentity,
    report: ReportBody | None,
    routes: frozenset[str],
    builtin_tools: frozenset[str],
) -> bytes:
    """Return one whole archive or fail, using only trusted snapshots and allow-lists.

    A report must already be authorized, and request IDs are correlation, not authority.
    This assembler does not establish whether the caller can see the engine source.
    """
    if now.utcoffset() is None:
        raise ValueError("The diagnostic bundle clock must be timezone aware.")
    now = now.astimezone(UTC)
    selection = _selection(now, report)
    collected = _collect(_Rows(files, routes, builtin_tools), selection)
    output = io.BytesIO()
    with ZipFile(output, "w", allowZip64=False) as archive:
        # ZipInfo supplies a fixed timestamp, so member metadata uses no local clock.
        archive.writestr(
            ZipInfo("manifest.json"), _json(_manifest(now, identity, report, selection, collected))
        )
        archive.writestr(ZipInfo("engine-lines.jsonl"), collected.lines.getvalue())
        archive.writestr(ZipInfo("errors.json"), _json(list[JsonValue](collected.errors)))
        if report is not None:
            archive.writestr(ZipInfo("report.json"), _json(project_report(report, routes)))
    if output.tell() > MAX_BUNDLE_BYTES:
        raise SourceTooLarge("The diagnostic bundle exceeds the size limit.")
    return output.getvalue()
