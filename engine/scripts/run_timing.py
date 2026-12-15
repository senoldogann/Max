"""Print one run's step timing table from its persisted events (task 690).

Usage, from ``engine/``: ``python scripts/run_timing.py DATABASE RUN_ID``.
Each row is one desktop step: its call id, step index and integer clocks in
milliseconds. Only lengths, ids and milliseconds are printed, never words.
"""

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from maxd.tool_steps import tool_step_from_dict

TAB = chr(9)
NL = chr(10)
HEADER = (
    "step",
    "call_id",
    "model_gap_ms",
    "gate_ms",
    "dispatch_ms",
    "settle_ms",
    "ttft_ms",
)


def timing_rows(database_path: Path, run_id: str) -> list[dict[str, object]]:
    """Every desktop step timing recorded for ``run_id``, in event order."""
    database = database_path.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(database, uri=True)) as connection:
        rows = connection.execute(
            "SELECT data FROM run_events WHERE run_id = ? AND type = 'tool_step' ORDER BY id ASC",
            (run_id,),
        ).fetchall()
    result: list[dict[str, object]] = []
    for (raw,) in rows:
        step = tool_step_from_dict(json.loads(raw))
        for timing in step.timings:
            result.append(
                {
                    "step": timing.index,
                    "call_id": step.call_id,
                    "model_gap_ms": timing.model_gap_ms,
                    "gate_ms": timing.gate_ms,
                    "dispatch_ms": timing.dispatch_ms,
                    "settle_ms": timing.settle_ms,
                    "ttft_ms": timing.ttft_ms,
                }
            )
    return result


def render_table(rows: list[dict[str, object]]) -> str:
    """A plain tab-separated header and one row per measured step."""
    lines = [TAB.join(HEADER)]
    for row in rows:
        lines.append(
            TAB.join("-" if row[column] is None else str(row[column]) for column in HEADER)
        )
    return NL.join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: run_timing.py DATABASE RUN_ID", file=sys.stderr)
        return 2
    database_path, run_id = args
    print(render_table(timing_rows(Path(database_path), run_id)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
