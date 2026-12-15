"""The terminal ``error`` events of runs, read back as typed events."""

import json
from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.json_types import JsonObject
from maxd.providers.base import Error
from maxd.providers.events import event_from_dict
from maxd.store.db import connect


def terminal_error(database_path: Path, run_id: str) -> Error | None:
    """The last ``error`` event of a run, or ``None`` when it has none."""
    with closing(connect(database_path)) as connection:
        row = cast(
            "tuple[str] | None",
            connection.execute(
                "SELECT data FROM run_events WHERE run_id = ? AND type = 'error'"
                " ORDER BY id DESC LIMIT 1",
                (run_id,),
            ).fetchone(),
        )
    if row is None:
        return None
    event = event_from_dict(cast(JsonObject, json.loads(row[0])))
    return event if isinstance(event, Error) else None


def terminal_errors(database_path: Path, run_ids: list[str]) -> dict[str, Error]:
    """The last ``error`` event of each run, in one indexed read.

    The messages route used to ask per failed run, and each ask scanned
    ``run_events``; the (run_id, id) index serves this.
    """
    if not run_ids:
        return {}
    placeholders = ", ".join("?" for _ in run_ids)
    with closing(connect(database_path)) as connection:
        rows = cast(
            "list[tuple[str, str]]",
            connection.execute(
                "SELECT run_id, data FROM run_events"
                f" WHERE run_id IN ({placeholders}) AND type = 'error' ORDER BY id ASC",
                run_ids,
            ).fetchall(),
        )
    errors: dict[str, Error] = {}
    for run_id, data in rows:
        event = event_from_dict(cast(JsonObject, json.loads(data)))
        if isinstance(event, Error):
            errors[run_id] = event
    return errors
