"""SQLite-backed problem reports shared by the device API and the local CLI."""

import sqlite3
import time
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, cast
from uuid import UUID

from maxd import __version__
from maxd.problem_reports import (
    Platform,
    ReportBody,
    ReportSubmission,
    report_body_sha256,
)
from maxd.store.db import connect_existing
from maxd.store.report_files import (
    publish_screenshot,
    remove_abandoned_screenshots,
    stage_screenshot,
)

MAX_PER_HOUR = 30
MAX_OPEN = 200
MAX_SCREENSHOT_TOTAL = 500 * 1024 * 1024
type ReportStatus = Literal["open", "closed"]
type SubmitResult = Literal["created", "replayed", "conflict"]
_CLOSED_ERROR = "Closing a report requires 1-512 characters."
# Select only the report data the diagnostic projection needs. Keep required
# private fields as fixed placeholders so the existing typed decoder applies.
_DIAGNOSTIC_BODY = """
    SELECT json_set(
        json_remove(body_json, '$.conversation_id', '$.screenshot_jpeg'),
        '$.note', '<omitted>',
        '$.device_model', '<omitted>'
    )
    FROM problem_reports
    WHERE id=?
"""


class ReportRateLimited(Exception):
    """The device already made 30 new reports in the last hour."""


class ReportCapacity(Exception):
    def __init__(self, open_reports: int, screenshot_bytes: int) -> None:
        super().__init__("Problem report capacity reached")
        self.open_reports = open_reports
        self.screenshot_bytes = screenshot_bytes


@dataclass(frozen=True, slots=True)
class ReportListRow:
    id: str
    platform: Platform
    screen: str
    received_at: str
    status: ReportStatus
    has_screenshot: bool


@dataclass(frozen=True, slots=True)
class ReportRow:
    body_json: str
    device_id: int
    engine_version: str
    received_at: str
    body_sha256: str
    status: ReportStatus
    closed_by: str | None
    closed_at: str | None
    has_screenshot: bool
    screenshot_path: Path | None

    def as_json(self) -> dict[str, object]:
        body = ReportBody.model_validate_json(self.body_json)
        payload: dict[str, object] = body.model_dump(
            mode="json", by_alias=True, exclude={"screenshot_jpeg"}
        )
        return payload | {
            "device_id": self.device_id,
            "engine_version": self.engine_version,
            "received_at": self.received_at,
            "body_sha256": self.body_sha256,
            "status": self.status,
            "closed_by": self.closed_by,
            "closed_at": self.closed_at,
            "has_screenshot": self.has_screenshot,
            "screenshot_path": str(self.screenshot_path) if self.screenshot_path else None,
        }


def _capacity(db: sqlite3.Connection) -> tuple[int, int]:
    return cast(
        "tuple[int, int]",
        db.execute(
            "SELECT count(*), coalesce(sum(screenshot_bytes), 0)"
            " FROM problem_reports WHERE status = 'open'"
        ).fetchone(),
    )


def _require_capacity(db: sqlite3.Connection, incoming_bytes: int) -> None:
    opened, used = _capacity(db)
    if opened >= MAX_OPEN or used + incoming_bytes > MAX_SCREENSHOT_TOTAL:
        raise ReportCapacity(opened, used)


def _require_rate(db: sqlite3.Connection, device_id: int, now: datetime) -> None:
    row = cast(
        "tuple[int]",
        db.execute(
            "SELECT count(*) FROM problem_report_admissions WHERE device_id=? AND received_at>?",
            (device_id, now.timestamp() - 3600),
        ).fetchone(),
    )
    if row[0] >= MAX_PER_HOUR:
        raise ReportRateLimited


def _same_body(stored_sha256: str, report: ReportSubmission) -> bool:
    if stored_sha256 == report.body_sha256:
        return True
    # #1153 briefly stored no-metrics bodies with "app_metrics":null. Accept
    # that one alternate digest only for a body without metrics.
    return report.body.app_metrics is None and stored_sha256 == report_body_sha256(
        report.body, include_empty_metrics=True
    )


def _find(db: sqlite3.Connection, key: UUID) -> tuple[str, int] | None:
    return cast(
        "tuple[str, int] | None",
        db.execute(
            "SELECT body_sha256, screenshot_bytes FROM problem_reports WHERE id=?", (str(key),)
        ).fetchone(),
    )


@dataclass(frozen=True, slots=True)
class ReportStore:
    database_path: Path
    screenshots: Path

    @contextmanager
    def _writer(self) -> Generator[sqlite3.Connection]:
        with closing(connect_existing(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def admit(self, key: UUID, device_id: int, now: datetime) -> None:
        """Reject a new over-budget report before the HTTP request reads any body."""
        with closing(connect_existing(self.database_path)) as db:
            if _find(db, key) is None:
                _require_rate(db, device_id, now)

    def submit(self, report: ReportSubmission, device_id: int, now: datetime) -> SubmitResult:
        """Record one report; the screenshot is written and synced before the writer lock.

        Staging a screenshot of up to 4 MiB inside BEGIN IMMEDIATE held every
        other store writer for its fsync. Inside the lock only the checks, the
        INSERT and the rename remain; a staged file nobody publishes is
        removed when the stage ends.
        """
        with (
            stage_screenshot(self.screenshots, report.screenshot) as temporary,
            self._writer() as db,
        ):
            return self._submit_staged(db, report, device_id, now, temporary)

    def _submit_staged(
        self,
        db: sqlite3.Connection,
        report: ReportSubmission,
        device_id: int,
        now: datetime,
        temporary: Path | None,
    ) -> SubmitResult:
        key = report.body.id
        target = self.screenshot_path(key)
        existing = _find(db, key)
        if existing is not None:
            if not _same_body(existing[0], report):
                return "conflict"
            # Closing clears the stored size and never permits a replay to
            # re-create the screenshot, including after a later reopen.
            if existing[1] and not target.is_file():
                self._remove_abandoned(db)
                publish_screenshot(temporary, target)
            return "replayed"

        # A second check in this same SQLite writer transaction prevents
        # concurrent new requests from exceeding either bound.
        size = len(report.screenshot) if report.screenshot is not None else 0
        _require_rate(db, device_id, now)
        _require_capacity(db, size)
        self._remove_abandoned(db)
        _insert(db, report, device_id, now, size)
        publish_screenshot(temporary, target)
        return "created"

    def _remove_abandoned(self, db: sqlite3.Connection) -> None:
        rows = cast(
            "list[tuple[str]]",
            db.execute("SELECT id FROM problem_reports WHERE has_screenshot = 1").fetchall(),
        )
        remove_abandoned_screenshots(self.screenshots, {key for (key,) in rows}, time.time())

    def screenshot_path(self, key: UUID) -> Path:
        return self.screenshots / f"{key}.jpg"

    def list(self, status: ReportStatus | None) -> list[ReportListRow]:
        with closing(connect_existing(self.database_path)) as db:
            rows = cast(
                "list[tuple[str, Platform, str, str, ReportStatus, int]]",
                db.execute(
                    "SELECT id, platform, json_extract(body_json, '$.screen'), received_at,"
                    " status, has_screenshot FROM problem_reports"
                    " WHERE (? IS NULL OR status=?) ORDER BY received_at DESC, id",
                    (status, status),
                ).fetchall(),
            )
        return [
            ReportListRow(key, platform, screen, at, state, bool(image))
            for key, platform, screen, at, state, image in rows
        ]

    def show(self, key: UUID) -> ReportRow | None:
        with closing(connect_existing(self.database_path)) as db:
            row = cast(
                "tuple[str, int, str, str, str, ReportStatus, str | None, str | None, int] | None",
                db.execute(
                    "SELECT body_json, device_id, engine_version, received_at, body_sha256,"
                    " status, closed_by, closed_at, has_screenshot"
                    " FROM problem_reports WHERE id=?",
                    (str(key),),
                ).fetchone(),
            )
        if row is None:
            return None
        *_, image = row
        path = self.screenshot_path(key)
        return ReportRow(*row[:-1], bool(image), path if image and path.is_file() else None)

    def for_device_diagnostics(self, key: UUID, device_id: int) -> ReportBody | None:
        """Read only a report filed by this device; unknown and unowned look alike."""
        with closing(connect_existing(self.database_path)) as db:
            row = cast(
                tuple[str] | None,
                db.execute(_DIAGNOSTIC_BODY + " AND device_id=?", (str(key), device_id)).fetchone(),
            )
        return None if row is None else ReportBody.model_validate_json(row[0])

    def for_local_diagnostics(self, key: UUID) -> ReportBody | None:
        """Lookup for the authenticated Mac device on the local listener only."""
        with closing(connect_existing(self.database_path)) as db:
            row = cast(tuple[str] | None, db.execute(_DIAGNOSTIC_BODY, (str(key),)).fetchone())
        return None if row is None else ReportBody.model_validate_json(row[0])

    def close(self, key: UUID, by: str, now: datetime) -> bool:
        if not by.strip() or len(by) > 512:
            raise ValueError(_CLOSED_ERROR)
        with self._writer() as db:
            updated = db.execute(
                "UPDATE problem_reports SET status='closed', closed_by=?, closed_at=?,"
                " screenshot_bytes=0, has_screenshot=0 WHERE id=?",
                (by, now.isoformat(), str(key)),
            )
            changed = bool(updated.rowcount)
        if changed:
            self._remove_unreferenced_screenshot(key)
        return changed

    def reopen(self, key: UUID) -> bool:
        with self._writer() as db:
            row = db.execute(
                "SELECT status FROM problem_reports WHERE id=?", (str(key),)
            ).fetchone()
            if row is None:
                return False
            if row[0] == "closed":
                _require_capacity(db, 0)
                db.execute(
                    "UPDATE problem_reports SET status='open', closed_by=NULL, closed_at=NULL"
                    " WHERE id=?",
                    (str(key),),
                )
            return True

    def delete(self, key: UUID) -> bool:
        with self._writer() as db:
            updated = db.execute("DELETE FROM problem_reports WHERE id=?", (str(key),))
            changed = bool(updated.rowcount)
        if changed:
            self._remove_unreferenced_screenshot(key)
        return changed

    def _remove_unreferenced_screenshot(self, key: UUID) -> None:
        # The metadata change already committed. A racing re-submit after
        # delete may have published a replacement under this same ID.
        with self._writer() as db:
            row = _find(db, key)
            if row is None or row[1] == 0:
                self.screenshot_path(key).unlink(missing_ok=True)


def _insert(
    db: sqlite3.Connection, report: ReportSubmission, device_id: int, now: datetime, size: int
) -> None:
    body = report.body
    metadata = body.model_dump_json(by_alias=True, exclude={"screenshot_jpeg"})
    # The writer lock covers the lookup, admission and insert; the uniqueness
    # constraint is still the source of truth for retries of the same ID.
    result = db.execute(
        "INSERT INTO problem_reports (id, platform, body_json, device_id, engine_version,"
        " received_at, body_sha256, status, screenshot_bytes, has_screenshot)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?) ON CONFLICT(id) DO NOTHING",
        (
            str(body.id),
            body.platform,
            metadata,
            device_id,
            __version__,
            now.isoformat(),
            report.body_sha256,
            size,
            int(size > 0),
        ),
    )
    if result.rowcount != 1:
        raise RuntimeError("Report ID appeared during the writer transaction")
    db.execute(
        "DELETE FROM problem_report_admissions WHERE received_at<=?", (now.timestamp() - 3600,)
    )
    db.execute(
        "INSERT INTO problem_report_admissions (device_id, received_at) VALUES (?, ?)",
        (device_id, now.timestamp()),
    )
