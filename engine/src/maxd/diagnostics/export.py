"""Build the one zip a support bundle is, from what is on disk (task 366).

The engine lines are copied from the sink's file; nothing is scrubbed here,
because the sink wrote typed lines only. ``maxd.log`` and ``agent.log`` are
never read into the bundle, so no exception text and no message text can reach
it. The report is copied as it was stored, with its note and its screenshot
left out unless the owner asked for them (``--with-note``, ``--with-screenshot``).
"""

import json
import os
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast, get_args
from uuid import UUID

from maxd import __version__
from maxd.api.auth import API_VERSION
from maxd.diagnostics.manifest import (
    Manifest,
    Selection,
    build,
    os_version,
    report_id,
    version,
)
from maxd.diagnostics.sink import BACKUP_COUNT, FILE_MODE, SINK_FILE_NAME
from maxd.problem_reports import HttpEvent, ReportBody
from maxd.providers.base import ErrorCode
from maxd.settings import Settings
from maxd.store.reports import ReportRow

MAX_ERRORS = 50
"""How many error entries ``errors.json`` may carry."""
MAX_INSTALL_LINES = 50
"""How many lines of ``engine-install.log`` the tail member may carry."""
MAX_INSTALL_BYTES = 8 * 1024
"""How many bytes of that tail may be written."""
LAST_HOUR = timedelta(hours=1)
"""The window of a plain export: one hour back from now."""
INSTALL_LOG_NAME = "engine-install.log"
"""The installer's log, in the engine's log folder."""
RECEIPT_NAME = ".max-version"
"""The install receipt: one line, the installed build id."""
BUILD_ID_NAME = "build-id"
"""The build id of this engine tree, written next to the package."""

type Line = dict[str, object]
"""One sink line as it was read back: ``at``, ``kind`` and the line's fields."""


@dataclass(frozen=True, slots=True)
class BundleRequest:
    """What the owner asked for: one destination, the flags, an optional report."""

    destination: Path
    report_key: UUID | None
    with_note: bool
    with_screenshot: bool


def line_files(directory: Path) -> list[Path]:
    """The sink's files, oldest first, so a bundle reads them in write order."""
    names = [f"{SINK_FILE_NAME}.{number}" for number in range(BACKUP_COUNT, 0, -1)]
    names.append(SINK_FILE_NAME)
    return [directory / name for name in names if (directory / name).is_file()]


def read_lines(directory: Path) -> list[Line]:
    """Every sink line on disk, skipping a line that is not a JSON object."""
    lines: list[Line] = []
    for path in line_files(directory):
        for raw in path.read_text("utf-8", errors="replace").splitlines():
            try:
                payload: object = json.loads(raw)
            except ValueError:
                continue
            if isinstance(payload, dict):
                mapping = cast("dict[object, object]", payload)
                lines.append({str(key): value for key, value in mapping.items()})
    return lines


def line_time(line: Line) -> datetime | None:
    """The line's ``at``, or ``None`` when it is missing or not a timestamp."""
    value = line.get("at")
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def report_request_ids(row: ReportRow) -> set[str]:
    """The request ids the report's own HTTP events carry.

    These are the ids the engine wrote in its ``run_admitted`` and
    ``request_answered`` lines, so the report names the run without a new
    field in the report body.
    """
    body = ReportBody.model_validate_json(row.body_json)
    events = [*body.events, *body.previous_session_events]
    return {
        str(event.request_id)
        for event in events
        if isinstance(event, HttpEvent) and event.request_id is not None
    }


def admitted_run_ids(lines: list[Line], request_ids: set[str]) -> set[str]:
    """The runs whose admission carries one of ``request_ids``."""
    runs: set[str] = set()
    for line in lines:
        if line.get("kind") != "run_admitted" or line.get("request_id") not in request_ids:
            continue
        run = line.get("run_id")
        if isinstance(run, str):
            runs.add(run)
    return runs


def select_for_report(lines: list[Line], request_ids: set[str]) -> list[Line]:
    """The lines that belong to the report: its requests and their runs.

    Two passes, because a run's later lines carry ``run_id`` only: the first
    finds the runs of the report's requests, the second keeps every line of
    those runs and every line of those requests.
    """
    runs = admitted_run_ids(lines, request_ids)
    return [
        line
        for line in lines
        if line.get("request_id") in request_ids or line.get("run_id") in runs
    ]


def in_window(lines: list[Line], selection: Selection) -> list[Line]:
    """The lines stamped between ``selection.start`` and ``selection.end``."""
    kept: list[Line] = []
    for line in lines:
        at = line_time(line)
        if at is not None and selection.start <= at <= selection.end:
            kept.append(line)
    return kept


def error_entries(lines: list[Line]) -> list[dict[str, object]]:
    """The last ``MAX_ERRORS`` codes of these lines, with their times.

    ``code`` is the engine's ``ErrorCode``; the selection window is the
    bundle's own, so a named report carries no error from outside it. A code
    the engine no longer knows is written as ``<other>``.
    """
    known = set(get_args(ErrorCode))
    entries: list[dict[str, object]] = []
    for line in lines:
        code = line.get("code")
        if not isinstance(code, str):
            continue
        entries.append(
            {
                "at": line.get("at"),
                "kind": line.get("kind"),
                "code": code if code in known else "<other>",
            }
        )
    return entries[-MAX_ERRORS:]


def install_tail(log_dir: Path) -> bytes:
    """The last lines of the installer's log, at most ``MAX_INSTALL_BYTES``."""
    path = log_dir / INSTALL_LOG_NAME
    if not path.is_file():
        return b""
    text = path.read_text("utf-8", errors="replace")
    tail = "\n".join(text.splitlines()[-MAX_INSTALL_LINES:])
    return tail.encode()[:MAX_INSTALL_BYTES]


def receipt(directory: Path) -> str | None:
    """The build id in ``directory``'s receipt, or ``None``."""
    path = directory / RECEIPT_NAME
    if not path.is_file():
        return None
    return path.read_text("utf-8", errors="replace").strip()[:64]


def installed_build(package_dir: Path) -> str:
    """The receipt's build id, judged as a build id and never as free text."""
    for candidate in (package_dir.parents[1], package_dir.parents[0]):
        value = receipt(candidate)
        if value is not None:
            return build(value)
    return build(None)


def manifest(settings: Settings, selection: Selection, row: ReportRow | None) -> Manifest:
    """The manifest for this bundle, with every string typed."""
    package_dir = Path(__file__).resolve().parents[1]
    body = ReportBody.model_validate_json(row.body_json) if row is not None else None
    build_path = package_dir / BUILD_ID_NAME
    return Manifest(
        created_at=datetime.now(UTC),
        selection=selection,
        report_id=report_id(str(body.id)) if body is not None else report_id(None),
        app_version=version(body.app_version if body is not None else None),
        engine_version=version(__version__),
        build_id=build(build_path.read_text().strip() if build_path.is_file() else None),
        api_version=body.api_version if body is not None else API_VERSION,
        os_version=os_version(body.os_version if body is not None else None),
        install_receipt=installed_build(package_dir),
    )


def report_member(row: ReportRow, with_note: bool) -> bytes:
    """The report as one JSON member, its note left out unless asked for."""
    payload = row.as_json()
    if not with_note:
        payload.pop("note", None)
    return (json.dumps(payload, indent=2) + "\n").encode()


def _encoded_lines(lines: list[Line]) -> bytes:
    return b"".join((json.dumps(line, separators=(",", ":")) + "\n").encode() for line in lines)


def _members(
    bundle_manifest: Manifest, report: bytes | None, lines: list[Line], install: bytes
) -> list[tuple[str, bytes]]:
    members = [("manifest.json", bundle_manifest.encoded())]
    if report is not None:
        members.append(("report.json", report))
    members.append(("engine-lines.jsonl", _encoded_lines(lines)))
    members.append(("errors.json", (json.dumps(error_entries(lines), indent=2) + "\n").encode()))
    members.append(("install.log.tail", install))
    return members


def write_bundle(destination: Path, members: list[tuple[str, bytes]]) -> None:
    """Write the zip at ``destination``, mode 0600, never through a link."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.tmp")
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, FILE_MODE
    )
    try:
        with (
            os.fdopen(descriptor, "wb") as handle,
            zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive,
        ):
            for name, data in members:
                archive.writestr(name, data)
        temporary.replace(destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    os.chmod(destination, FILE_MODE)


def build_bundle(settings: Settings, request: BundleRequest, row: ReportRow | None) -> Path:
    """Build the bundle ``request`` names, from ``row`` when a report was asked for."""
    if request.report_key is not None and row is None:
        raise LookupError("Problem report not found.")
    now = datetime.now(UTC)
    lines = read_lines(settings.log_dir)
    if row is not None:
        selection = Selection("report", now - LAST_HOUR, now)
        selected = select_for_report(lines, report_request_ids(row))
        report = report_member(row, request.with_note)
        if request.with_screenshot and row.screenshot_path is not None:
            extra = row.screenshot_path.read_bytes()
        else:
            extra = None
    else:
        selection = Selection("last_hour", now - LAST_HOUR, now)
        selected = in_window(lines, selection)
        report = None
        extra = None
    members = _members(
        manifest(settings, selection, row), report, selected, install_tail(settings.log_dir)
    )
    if extra is not None:
        members.append(("screenshot.jpg", extra))
    write_bundle(request.destination, members)
    return request.destination
