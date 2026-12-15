"""Local, aggregate-only health reporting from the existing run store."""

import asyncio
import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from maxd.claude_updates import ClaudeUpdateStatus, check_claude_updates
from maxd.health_repair import repair_proposals


@dataclass(frozen=True, slots=True)
class Outcomes:
    done: int
    error: int


@dataclass(frozen=True, slots=True)
class HealthReport:
    as_of: str
    last_24_hours: Outcomes
    previous_24_hours: Outcomes
    queued: int
    running: int
    claude_code: ClaudeUpdateStatus | None = None


def read_health_report(database: Path, as_of: datetime) -> HealthReport:
    """Read two half-open UTC windows and the current backlog in one SQLite snapshot."""
    now = as_of.astimezone(UTC).replace(microsecond=0)
    # Run timestamps are ISO UTC with optional microseconds. Whole-second
    # prefixes sort before both spellings of that second.
    end, middle, start = (
        (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S") for days in range(3)
    )
    sql = """
        SELECT
            count(*) FILTER (WHERE status = 'done' AND finished_at >= :middle),
            count(*) FILTER (WHERE status = 'error' AND finished_at >= :middle),
            count(*) FILTER (WHERE status = 'done' AND finished_at < :middle),
            count(*) FILTER (WHERE status = 'error' AND finished_at < :middle),
            count(*) FILTER (WHERE status = 'queued'),
            count(*) FILTER (WHERE status = 'running')
        FROM runs
        WHERE status IN ('queued', 'running') OR (finished_at >= :start AND finished_at < :end)
    """
    with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)) as conn:
        row = cast(
            tuple[int, int, int, int, int, int],
            conn.execute(sql, {"start": start, "middle": middle, "end": end}).fetchone(),
        )
    return HealthReport(now.isoformat(), Outcomes(*row[:2]), Outcomes(*row[2:4]), *row[4:])


def report_values(report: HealthReport) -> dict[str, object]:
    """Render the same facts and diagnosis-only proposals for both report surfaces."""
    return {
        **asdict(report),
        "repair_proposals": [asdict(item) for item in repair_proposals(report.claude_code)],
    }


def _now() -> datetime:
    return datetime.now(UTC)


def print_health_report(database: Path) -> int:
    try:
        report = read_health_report(database, _now())
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorname", "SQLITE_ERROR")
        print(
            f"Cannot read the Max database ({code}). Check Max and its data directory.",
            file=sys.stderr,
        )
        return 1
    status = asyncio.run(check_claude_updates())
    print(json.dumps(report_values(replace(report, claude_code=status)), indent=2))
    return 0
