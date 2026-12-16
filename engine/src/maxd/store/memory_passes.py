"""How often the background memory passes ran, for diagnostics (task 836).

The reflection and review passes leave no Activity row, so nothing the
owner could open said whether they ever ran. This counts their run rows
over the last 24 hours, grouped by kind and status.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from maxd.store.db import connect
from maxd.store.runs import MEMORY_BACKGROUND_KINDS


@dataclass(frozen=True, slots=True)
class MemoryPassCount:
    """Runs of one memory pass kind that ended (or sit) in one status."""

    kind: str
    status: str
    count: int


def memory_passes_last_24h(database_path: Path, now: datetime) -> tuple[MemoryPassCount, ...]:
    """Reflection and review run counts since ``now`` minus 24 hours.

    Ordered by kind, then status, so the answer is stable to read and
    to test. A kind with no run in the window has no row: zero passes
    reads as an empty list, never as a missing answer.
    """
    since = (now - timedelta(hours=24)).isoformat()
    kinds = sorted(MEMORY_BACKGROUND_KINDS)
    placeholders = ", ".join("?" for _ in kinds)
    with closing(connect(database_path)) as connection:
        rows = connection.execute(
            "SELECT kind, status, COUNT(*) FROM runs"
            f" WHERE kind IN ({placeholders}) AND created_at >= ?"
            " GROUP BY kind, status ORDER BY kind, status",
            (*kinds, since),
        ).fetchall()
    return tuple(
        MemoryPassCount(kind=kind, status=status, count=count) for kind, status, count in rows
    )
