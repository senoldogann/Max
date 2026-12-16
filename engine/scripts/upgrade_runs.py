"""Read the scratch upgrade database and the client-facing views of its runs."""

import sqlite3
import time
import urllib.request
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path
from typing import cast

from upgrade_client import TIMEOUT_SECONDS, ApiError, Client
from upgrade_json import Json, JsonObject, as_object, field, objects, parse, text

HISTORY_SECTIONS = ("runs", "events", "replay", "activity")
type RunHistory = dict[str, list[JsonObject]]
#: The keyed migration that marks stored runs that started (task 723).
STARTED_RUN_BACKFILL = "m20261216165408_started_run_context"


def history_to_json(history: RunHistory) -> JsonObject:
    return {name: list[Json](history[name]) for name in HISTORY_SECTIONS}


def history_from_json(value: Json) -> RunHistory:
    rows = as_object(value)
    return {name: objects(field(rows, name)) for name in HISTORY_SECTIONS}


def empty_history() -> RunHistory:
    return {name: [] for name in HISTORY_SECTIONS}


def backfilled_history(history: RunHistory, assistant_run_ids: set[str]) -> RunHistory:
    """The run history as the started-run backfill leaves it (task 723).

    Migration m20261216165408 sets ``chat_started = 1`` on a run that
    shows it started: status ``done`` or ``running``, or an assistant
    reply. A seeded OLD engine before that migration stores such runs
    with 0, so the upgraded value 1 is the documented backfill, not lost
    data. Any other run, and every other field, must stay as seeded.
    """
    return {
        **history,
        "runs": [_backfilled_run(row, assistant_run_ids) for row in history["runs"]],
    }


def _backfilled_run(row: JsonObject, assistant_run_ids: set[str]) -> JsonObject:
    started = row.get("status") in ("done", "running") or row.get("id") in assistant_run_ids
    if row.get("chat_started") == 0 and started:
        return {**row, "chat_started": 1}
    return row


def applied_migrations(data_dir: Path) -> frozenset[str]:
    """The keyed migration ids the scratch store records as applied."""
    database = (data_dir / "maxd.sqlite3").absolute().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(database, uri=True)) as conn:
            table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'keyed_migrations'"
            ).fetchone()
            if table is None:
                return frozenset()
            rows: list[tuple[str]] = conn.execute("SELECT id FROM keyed_migrations").fetchall()
    except sqlite3.Error as error:
        raise ApiError(f"reading the scratch migration ledger: {error}") from error
    return frozenset(row[0] for row in rows)


def _stored(data_dir: Path) -> tuple[list[JsonObject], list[JsonObject]]:
    database = (data_dir / "maxd.sqlite3").absolute().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(database, uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            runs = [cast(JsonObject, dict(row)) for row in conn.execute("SELECT * FROM runs")]
            events = [
                cast(JsonObject, dict(row))
                for row in conn.execute("SELECT * FROM run_events ORDER BY id")
            ]
    except sqlite3.Error as error:
        raise ApiError(f"reading the scratch run history: {error}") from error
    for event in events:
        event["data"] = parse(text(event, "data"))
    return runs, events


def replay_rows(run_id: str, stream: Iterable[bytes]) -> list[JsonObject]:
    """Decode the engine's SSE id/data frames, with explicit order and terminal state."""
    return list(_event_rows(run_id, stream))


def _event_rows(run_id: str, stream: Iterable[bytes]) -> Iterator[JsonObject]:
    previous_id: int | None = None
    event_id: int | None = None
    data: list[str] = []
    for raw in stream:
        line = raw.decode().rstrip("\r\n")
        if line.startswith("id:"):
            event_id = int(line[3:].strip())
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        elif not line and data:
            if event_id is None or (previous_id is not None and event_id <= previous_id):
                raise ApiError(f"run {run_id} replay has a missing or unordered event id")
            event = as_object(parse("\n".join(data)))
            yield {"id": event_id, "run_id": run_id, "event": event}
            previous_id = event_id
            if text(event, "type") in ("done", "error"):
                return
            event_id = None
            data.clear()
    raise ApiError(f"run {run_id} replay ended without a terminal event")


def wait_for_scripted_text(client: Client, run_id: str) -> None:
    """Running precedes the provider: stop only after it took this scripted turn."""
    request = urllib.request.Request(
        f"{client.base_url}/v1/runs/{run_id}/events",
        headers=client.headers(client.token),
    )
    deadline = time.monotonic() + TIMEOUT_SECONDS

    def bounded(stream: Iterable[bytes]) -> Iterator[bytes]:
        for raw in stream:
            if time.monotonic() >= deadline:
                raise ApiError(f"run {run_id} did not emit text before the scripted stop")
            yield raw

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            for row in _event_rows(run_id, bounded(response)):
                if text(as_object(row["event"]), "type") == "text_delta":
                    return
    except OSError as error:
        raise ApiError(f"waiting for text before stopping run {run_id}: {error}") from error
    raise ApiError(f"run {run_id} ended before the scripted stop")


def _replay(client: Client, run_id: str) -> list[JsonObject]:
    request = urllib.request.Request(
        f"{client.base_url}/v1/runs/{run_id}/events",
        headers=client.headers(client.token),
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return replay_rows(run_id, response)
    except OSError as error:
        raise ApiError(f"reading the event replay for run {run_id}: {error}") from error


def snapshot_run_history(client: Client, data_dir: Path) -> RunHistory:
    runs, events = _stored(data_dir)
    replay: list[JsonObject] = []
    ids = {text(row, "id") for row in runs if row["status"] in ("done", "error")}
    for run_id in sorted(ids):
        replay.extend(_replay(client, run_id))
    # Titles, details, actions and icons are derived UI presentation, not stored data.
    activity_keys = ("id", "conversation_id", "state", "time", "error_code")
    activity = [
        {key: field(row, key) for key in activity_keys}
        for row in objects(client.get("/v1/activity?limit=200"))
        if text(row, "id") in ids
    ]
    return {"runs": runs, "events": events, "replay": replay, "activity": activity}


def require_seed_history(history: RunHistory) -> None:
    runs = {text(row, "id"): text(row, "status") for row in history["runs"]}
    steps = {text(row, "run_id") for row in history["events"] if row.get("type") == "tool_call"}
    if "error" not in runs.values() or not any(runs.get(run) == "done" for run in steps):
        raise ApiError(
            "run seed did not persist both a failed run and a successful run with a tool step"
        )
    if not history["activity"]:
        raise ApiError("run seed did not produce any activity rows")
