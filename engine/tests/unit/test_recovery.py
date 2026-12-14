"""Crash recovery: which runs are in flight, and what recovery writes."""

import logging
from pathlib import Path

from maxd.providers.base import Done
from maxd.recovery import (
    IN_FLIGHT_STATUSES,
    INTERRUPTED_MESSAGE,
    interrupted_runs,
    recover_interrupted_runs,
)
from maxd.store import ConversationStore, RunStore
from maxd.store.runs import Run
from support.run_store import finish_run


def _run(run_id: str, status: str) -> Run:
    return Run(
        id=run_id,
        conversation_id="conversation",
        status=status,
        created_at="2026-12-10T00:00:00+00:00",
        finished_at=None,
    )


def _logger_with(records: list[logging.LogRecord]) -> logging.Logger:
    logger = logging.getLogger("maxd.test.recovery")
    handler = logging.Handler()

    def emit(record: logging.LogRecord) -> None:
        records.append(record)

    handler.emit = emit
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger


def test_interrupted_runs_keeps_only_in_flight_statuses() -> None:
    rows = [_run("a", "queued"), _run("b", "running"), _run("c", "done"), _run("d", "error")]

    picked = interrupted_runs(rows)

    assert [run.id for run in picked] == ["a", "b"]
    assert IN_FLIGHT_STATUSES == ("queued", "running")
    assert interrupted_runs([]) == ()


def test_recovery_writes_one_event_per_run_and_logs_the_count(tmp_path: Path) -> None:
    database_path = tmp_path / "maxd.sqlite3"
    conversation = ConversationStore(database_path).create_conversation(None)
    runs = RunStore(database_path)
    first = runs.create_run(conversation.id)
    second = runs.create_run(conversation.id)
    finished = runs.create_run(conversation.id)
    finish_run(runs, finished.id, Done())
    records: list[logging.LogRecord] = []

    recovered = recover_interrupted_runs(runs, _logger_with(records))

    assert recovered == 2
    for run in (first, second):
        stored = runs.get_run(run.id)
        assert stored is not None
        assert stored.status == "error"
        assert stored.finished_at is not None
        events = runs.list_events(run.id, 0)
        assert len(events) == 1
        assert events[0].type == "error"
        assert events[0].data == {
            "type": "error",
            "code": "interrupted",
            "message": INTERRUPTED_MESSAGE,
        }
    untouched = runs.get_run(finished.id)
    assert untouched is not None
    assert untouched.status == "done"
    assert [event.type for event in runs.list_events(finished.id, 0)] == ["done"]
    assert [(record.getMessage(), record.__dict__["count"]) for record in records] == [
        ("runs_interrupted", 2)
    ]


def test_recovery_of_a_clean_store_writes_nothing(tmp_path: Path) -> None:
    database_path = tmp_path / "maxd.sqlite3"
    conversation = ConversationStore(database_path).create_conversation(None)
    runs = RunStore(database_path)
    run = runs.create_run(conversation.id)
    finish_run(runs, run.id, Done())
    records: list[logging.LogRecord] = []

    assert recover_interrupted_runs(runs, _logger_with(records)) == 0
    assert [event.type for event in runs.list_events(run.id, 0)] == ["done"]
    assert [record.__dict__["count"] for record in records] == [0]
