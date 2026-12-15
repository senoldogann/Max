"""Format 1 ZIP assembly; callers authorize named reports and acquire source snapshots."""

import io
import json
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast
from zipfile import ZIP_STORED, ZipFile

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

    def includes(self, row: JsonObject, run_ids: set[str]) -> bool:
        at = _time(row)
        if self.requests is None:
            return self.start <= at <= self.end
        if at > self.end:
            return False
        request, run = row.get("request_id"), row.get("run_id")
        return (isinstance(request, str) and request in self.requests) or (
            isinstance(run, str) and run in run_ids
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


@dataclass(frozen=True, slots=True)
class _Rows:
    files: tuple[SourceFile, ...]
    routes: frozenset[str]
    tools: frozenset[str]

    def read(self) -> Iterator[JsonObject | None]:
        for source in self.files:
            for line in source.lines():
                if not line.endswith(b"\n"):
                    yield None
                    continue
                try:
                    value = cast(JsonValue, json.loads(line))
                except (ValueError, RecursionError):
                    yield None
                    continue
                yield (
                    project_sink_line(value, self.routes, self.tools)
                    if isinstance(value, dict)
                    else None
                )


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

    def see(self, row: JsonObject | None) -> None:
        if row is None:
            self.invalid += 1
            return
        at = _time(row)
        self.earliest = at if self.earliest is None else min(self.earliest, at)
        self.latest = at if self.latest is None else max(self.latest, at)

    def add(self, row: JsonObject) -> None:
        encoded = _json(row) + b"\n"
        if self.lines.tell() + len(encoded) > MAX_BUNDLE_BYTES:
            raise SourceTooLarge("The diagnostic bundle exceeds the size limit.")
        self.lines.write(encoded)
        at = _time(row)
        self.first_selected = at if self.first_selected is None else min(self.first_selected, at)
        code = row.get("code")
        if isinstance(code, str):
            self.errors.append({"at": row["at"], "code": code})


def _collect(rows: _Rows, selection: _Selection) -> _Collected:
    output = _Collected()
    run_ids: set[str] = set()
    for row in rows.read():
        output.see(row)
        if row is None:
            continue
        if selection.requests is None:
            if selection.includes(row, run_ids):
                output.add(row)
        elif row["kind"] in {"run_admitted", "gate_decision"}:
            request, run = row.get("request_id"), row.get("run_id")
            if (
                isinstance(request, str)
                and isinstance(run, str)
                and request in selection.requests
                and selection.includes(row, run_ids)
            ):
                run_ids.add(run)
    if selection.requests:
        for row in rows.read():
            if row is not None and selection.includes(row, run_ids):
                output.add(row)
    return output


def _manifest(
    now: datetime,
    identity: BundleIdentity,
    report: ReportBody | None,
    selection: _Selection,
    collected: _Collected,
) -> JsonObject:
    receipt = build_value(identity.install_receipt)
    # The phone timestamps completed HTTP calls, after Max admitted them.
    # An exact id match may safely extend a named selection back to its run.
    selected_start = collected.first_selected
    start = min(selection.start, selected_start) if selected_start else selection.start
    return {
        "format": 1,
        "created_at": now.isoformat(),
        "engine_version": version_value(identity.engine_version),
        "app_version": version_value(report.app_version if report else identity.app_version),
        "os_version": version_value(report.os_version if report else identity.os_version),
        "build_id": build_value(identity.build_id),
        "install_receipt": receipt,
        # The install receipt is the installed engine build, not an arbitrary label.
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
    """Return one whole archive or fail; never return a truncated export."""
    now = now.astimezone(UTC)
    selection = _selection(now, report)
    collected = _collect(_Rows(files, routes, builtin_tools), selection)
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=False) as archive:
        archive.writestr(
            "manifest.json", _json(_manifest(now, identity, report, selection, collected))
        )
        archive.writestr("engine-lines.jsonl", collected.lines.getvalue())
        archive.writestr("errors.json", _json(list[JsonValue](collected.errors)))
        if report is not None:
            archive.writestr("report.json", _json(project_report(report, routes)))
    if output.tell() > MAX_BUNDLE_BYTES:
        raise SourceTooLarge("The diagnostic bundle exceeds the size limit.")
    return output.getvalue()
