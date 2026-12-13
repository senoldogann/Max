"""Build the one zip a support bundle is, from what is on disk (task 366).

The engine lines are read back and projected to the fields of their own line
kind, so a line of a kind this format does not know, or with a field it does
not name, never leaves the Mac. ``maxd.log`` and ``agent.log`` are never read,
so no exception text and no message text can reach the bundle.

The report is built from its body and a typed set of row fields, never from
``ReportRow.as_json``: its note and ``closed_by`` leave only with
``--with-note``, and its screenshot only with ``--with-screenshot``. The
installer's log leaves only with ``--with-install-log``, cleaned by rules.
"""

import json
import os
import secrets
import zipfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast, get_args
from uuid import UUID

from maxd import __version__
from maxd.api.auth import API_VERSION
from maxd.build import InvalidEngineBuild, read_engine_build
from maxd.diagnostics.engine_line import Line, project
from maxd.diagnostics.install_log import install_tail
from maxd.diagnostics.manifest import (
    OTHER,
    LineCounts,
    Manifest,
    Selection,
    build,
    os_version,
    report_id,
    version,
)
from maxd.diagnostics.report_view import report_member
from maxd.diagnostics.sink import BACKUP_COUNT, FILE_MODE, SINK_FILE_NAME
from maxd.problem_reports import HttpEvent, ReportBody
from maxd.providers.base import ErrorCode
from maxd.settings import Settings
from maxd.store.reports import ReportRow

MAX_ERRORS = 50
"""How many error entries ``errors.json`` may carry."""
LAST_HOUR = timedelta(hours=1)
"""The window of a plain export: one hour back from now."""
RECEIPT_NAME = ".max-version"
"""The install receipt: one line, the installed build id."""
BUILD_ID_NAME = "build-id"
"""The build id of this engine tree, written next to the package."""


class ScreenshotMissing(Exception):
    """``--with-screenshot`` was asked for, but the report's screenshot file is gone."""


class MissingDestinationFolder(Exception):
    """The folder ``--out`` names does not exist, so no bundle is written there."""


@dataclass(frozen=True, slots=True)
class BundleRequest:
    """What the owner asked for: one destination, the flags, an optional report."""

    destination: Path
    report_key: UUID | None
    with_note: bool
    with_screenshot: bool
    with_install_log: bool


@dataclass(frozen=True, slots=True)
class SinkLines:
    """The lines read back, with the two counts the manifest reports."""

    lines: list[Line]
    skipped: int
    dropped: int


@dataclass(frozen=True, slots=True)
class ErrorEntry:
    """One error code with its time and line kind, as ``errors.json`` writes it."""

    at: str
    kind: str
    code: str


def line_files(directory: Path) -> list[Path]:
    """The sink's files, oldest first, so a bundle reads them in write order."""
    names = [f"{SINK_FILE_NAME}.{number}" for number in range(BACKUP_COUNT, 0, -1)]
    names.append(SINK_FILE_NAME)
    return [directory / name for name in names if (directory / name).is_file()]


def line_time(line: Line) -> datetime | None:
    """The line's ``at``, or ``None`` when it is missing, naive or not a stamp."""
    value = line.get("at")
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def read_sink(directory: Path) -> SinkLines:
    """Every usable sink line on disk, and what was left out.

    A line that is not a JSON object, or without a usable ``at``, is skipped and
    counted; a line of an unknown kind is dropped and counted. A known kind
    keeps its own fields only, each value checked against its declared type.
    """
    lines: list[Line] = []
    skipped = 0
    dropped = 0
    for path in line_files(directory):
        for raw in path.read_text("utf-8", errors="replace").splitlines():
            try:
                payload: object = json.loads(raw)
            except ValueError:
                skipped += 1
                continue
            if not isinstance(payload, dict):
                skipped += 1
                continue
            mapped = cast("dict[object, object]", payload)
            projected = project({str(key): value for key, value in mapped.items()})
            if projected is None:
                dropped += 1
                continue
            if line_time(projected) is None:
                skipped += 1
                continue
            lines.append(projected)
    return SinkLines(lines, skipped, dropped)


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
    """The runs whose admission carries one of ``request_ids``.

    ``<other>`` is never a run id: a line whose id this format could not read
    must not pull in every other line with the same unreadable value.
    """
    runs: set[str] = set()
    for line in lines:
        if line.get("kind") != "run_admitted" or line.get("request_id") not in request_ids:
            continue
        run = line.get("run_id")
        if isinstance(run, str) and run != OTHER:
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
    """The lines stamped inside ``selection``: both ends are not ``None`` here."""
    start, end = selection.start, selection.end
    if start is None or end is None:
        return []
    return [line for line in lines if (at := line_time(line)) is not None and start <= at <= end]


def report_window(lines: list[Line]) -> Selection:
    """The earliest and latest ``at`` of the selected lines; ``None`` when empty."""
    times = [at for line in lines if (at := line_time(line)) is not None]
    if not times:
        return Selection("report", None, None)
    return Selection("report", min(times), max(times))


def error_entries(lines: list[Line]) -> list[ErrorEntry]:
    """The last ``MAX_ERRORS`` codes of these lines, with their times.

    ``code`` is the engine's ``ErrorCode``; a code the engine no longer knows
    is written as ``<other>``, so ``errors.json`` keeps its shape.
    """
    known = set(get_args(ErrorCode))
    entries: list[ErrorEntry] = []
    for line in lines:
        code, at, kind = line.get("code"), line.get("at"), line.get("kind")
        if not (isinstance(code, str) and isinstance(at, str) and isinstance(kind, str)):
            continue
        entries.append(ErrorEntry(at, kind, code if code in known else OTHER))
    return entries[-MAX_ERRORS:]


def errors_json(lines: list[Line]) -> bytes:
    """``errors.json`` as one indented member."""
    payload = [asdict(entry) for entry in error_entries(lines)]
    return (json.dumps(payload, indent=2) + "\n").encode()


def receipt(directory: Path) -> str | None:
    """The build id in ``directory``'s receipt, or ``None``."""
    path = directory / RECEIPT_NAME
    if not path.is_file():
        return None
    return path.read_text("utf-8", errors="replace").strip()[:64]


def engine_build(path: Path) -> str:
    """The engine's build id, judged as a build id: a damaged file is ``<other>``."""
    try:
        return build(read_engine_build(path))
    except InvalidEngineBuild:
        return build(None)


def installed_build(package_dir: Path) -> str:
    """The receipt's build id, judged as a build id and never as free text."""
    for candidate in (package_dir.parents[1], package_dir.parents[0]):
        value = receipt(candidate)
        if value is not None:
            return build(value)
    return build(None)


def build_manifest(selection: Selection, body: ReportBody | None, counts: LineCounts) -> Manifest:
    """The manifest for this bundle, with every string typed."""
    package_dir = Path(__file__).resolve().parents[1]
    return Manifest(
        created_at=datetime.now(UTC),
        selection=selection,
        lines=counts,
        report_id=report_id(str(body.id)) if body is not None else report_id(None),
        app_version=version(body.app_version if body is not None else None),
        engine_version=version(__version__),
        build_id=engine_build(package_dir / BUILD_ID_NAME),
        api_version=API_VERSION,
        os_version=os_version(body.os_version if body is not None else None),
        install_receipt=installed_build(package_dir),
    )


def _encoded_lines(lines: list[Line]) -> bytes:
    return b"".join((json.dumps(line, separators=(",", ":")) + "\n").encode() for line in lines)


def _members(
    bundle_manifest: Manifest,
    report: bytes | None,
    lines: list[Line],
    install: bytes | None,
) -> list[tuple[str, bytes]]:
    members = [("manifest.json", bundle_manifest.encoded())]
    if report is not None:
        members.append(("report.json", report))
    members.append(("engine-lines.jsonl", _encoded_lines(lines)))
    members.append(("errors.json", errors_json(lines)))
    if install is not None:
        members.append(("install.log.tail", install))
    return members


def temporary_name(destination: Path) -> Path:
    """A fresh random name beside ``destination``, so two exports never collide."""
    return destination.with_name(f".{destination.name}.{secrets.token_hex(8)}.tmp")


def open_temporary(path: Path) -> int:
    """Create ``path`` for writing, mode 0600 before any byte.

    ``O_EXCL`` is what makes a link safe: POSIX refuses the open with
    ``EEXIST`` when the name is a symbolic link, so no separate ``O_NOFOLLOW``
    is needed and a link that is planted first cannot be written through.
    """
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    try:
        os.fchmod(descriptor, FILE_MODE)
    except BaseException:
        os.close(descriptor)
        path.unlink(missing_ok=True)
        raise
    return descriptor


def write_bundle(destination: Path, members: list[tuple[str, bytes]]) -> None:
    """Write the zip at ``destination``, mode 0600, never over a file that exists.

    The folder must already exist: an ``--out`` in a missing folder is refused
    by name, because a mistyped path must not leave a bundle where nobody
    looks (round 3, item 7).
    """
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"{destination} exists")
    parent = destination.parent
    if not parent.is_dir():
        raise MissingDestinationFolder(
            f"{parent} is not a folder; create it and run the export again."
        )
    temporary = temporary_name(destination)
    descriptor = open_temporary(temporary)
    try:
        handle = os.fdopen(descriptor, "wb")
    except BaseException:
        os.close(descriptor)
        temporary.unlink(missing_ok=True)
        raise
    try:
        with handle, zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in members:
                archive.writestr(name, data)
        temporary.replace(destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def build_bundle(settings: Settings, request: BundleRequest, row: ReportRow | None) -> Path:
    """Build the bundle ``request`` names, from ``row`` when a report was asked for."""
    if request.report_key is not None and row is None:
        raise LookupError("Problem report not found.")
    sink = read_sink(settings.log_dir)
    body = ReportBody.model_validate_json(row.body_json) if row is not None else None
    if row is not None:
        selected = select_for_report(sink.lines, report_request_ids(row))
        selection = report_window(selected)
        report = report_member(row, request.with_note)
    else:
        now = datetime.now(UTC)
        selection = Selection("last_hour", now - LAST_HOUR, now)
        selected = in_window(sink.lines, selection)
        report = None
    install = install_tail(settings.log_dir) if request.with_install_log else None
    counts = LineCounts(len(selected), sink.skipped, sink.dropped)
    members = _members(build_manifest(selection, body, counts), report, selected, install)
    if row is not None and request.with_screenshot:
        if row.screenshot_path is None:
            key = body.id if body is not None else request.report_key
            raise ScreenshotMissing(
                f"The screenshot of report {key} is missing;"
                " run the export again without --with-screenshot."
            )
        members.append(("screenshot.jpg", row.screenshot_path.read_bytes()))
    write_bundle(request.destination, members)
    return request.destination
