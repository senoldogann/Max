"""A follow-up keeps the turns of a run that started outside the chat queue.

Regression tests for finding 2 of dot's audit of main d7a237a5 (task 723):
Feed Generate and hook-triggered runs are stored ``running`` by
``store/run_queue.enqueue`` but left ``chat_started = 0``, so the history
filter in ``api/chat_history`` dropped both of their stored turns from the
next owner follow-up in the same chat. An ordinary scheduled chat run,
claimed through the chat queue, kept all three turns.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.api.chat_history import chat_history
from maxd.providers.base import Done
from maxd.schedules.models import ScheduleSpec
from maxd.store import RunStore, db, migrations
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue

_MIGRATION_ID = "m20261216165408_started_run_context"


def _follow_up_texts(path: Path, conversation_id: str) -> list[str]:
    """The provider history of an owner follow-up claimed in this chat."""
    admitted = accept_chat_message(
        path, conversation_id, "And what about tomorrow?", "claude-subscription", None
    )
    assert admitted is not None
    claimed = claim_next_chat_message(path, conversation_id)
    assert claimed is not None
    assert claimed.id == admitted
    history = chat_history(path, path.parent / "attachments", conversation_id, claimed.id)
    return [message.text for message in history]


def _finish(path: Path, run_id: str, reply: str) -> None:
    store = RunStore(path)
    run = store.get_run(run_id)
    assert run is not None
    assert store.finish_existing_run(run, Done(), reply)


def test_a_feed_follow_up_keeps_the_generate_turns(tmp_path: Path) -> None:
    """dot's audit (task 723, finding 2): the Generate prompt and its reply
    vanished from the follow-up's context."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    run = enqueue(
        path,
        MessageRun(
            None,
            "Write today's post",
            "claude-subscription",
            "ask_risky",
            None,
            kind="scheduled",
            feed=True,
        ),
    )
    assert run is not None
    _finish(path, run.id, "Today's post is ready.")
    assert _follow_up_texts(path, run.require_conversation_id()) == [
        "Write today's post",
        "Today's post is ready.",
        "And what about tomorrow?",
    ]


def test_a_hook_follow_up_keeps_the_hook_turns(tmp_path: Path) -> None:
    """dot's audit (task 723, finding 2): the hook prompt and its reply
    vanished from the follow-up's context."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    schedule = ScheduleStore(path).create(
        ScheduleSpec(prompt="Check the failing build", kind="cron", cron="0 10 * * 1"),
        datetime.now(UTC),
    )
    run = enqueue(
        path,
        MessageRun(
            None,
            "Check the failing build\n\nCI failed: build 42",
            "claude-subscription",
            "ask_risky",
            None,
            schedule,
            kind="scheduled",
        ),
    )
    assert run is not None
    _finish(path, run.id, "Build 42 failed in the parser.")
    assert _follow_up_texts(path, run.require_conversation_id()) == [
        "Check the failing build\n\nCI failed: build 42",
        "Build 42 failed in the parser.",
        "And what about tomorrow?",
    ]


def test_legacy_started_runs_are_marked_and_unstarted_ones_are_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dot's audit (task 723, finding 2): history stored before the fix has
    ``chat_started = 0`` on runs that really ran; the backfill marks those
    and only those, never a queued or skipped turn that must stay out of a
    later prompt."""
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.KEYED
    monkeypatch.setattr(migrations, "KEYED", tuple(m for m in shipped if m.id < _MIGRATION_ID))
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('chat', 'x', 'now')"
        )
        runs = [
            ("done-run", "done", True),
            ("running-run", "running", False),
            ("replied-error", "error", True),
            ("skipped-run", "error", False),
            ("queued-run", "queued", False),
        ]
        for run_id, status, replied in runs:
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at, chat_started)"
                " VALUES (?, 'chat', ?, 'now', 0)",
                (run_id, status),
            )
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id)"
                " VALUES (?, 'chat', 'user', ?, 'now', ?)",
                (f"user-{run_id}", run_id, run_id),
            )
            if replied:
                connection.execute(
                    "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id)"
                    " VALUES (?, 'chat', 'assistant', 'reply', 'now', ?)",
                    (f"reply-{run_id}", run_id),
                )
        connection.execute(
            "INSERT INTO run_events (run_id, type, data, created_at)"
            " VALUES ('skipped-run', 'error', '{}', 'now')"
        )
    monkeypatch.setattr(migrations, "KEYED", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        flags = dict(connection.execute("SELECT id, chat_started FROM runs").fetchall())
    assert flags == {
        "done-run": 1,
        "running-run": 1,
        "replied-error": 1,
        "skipped-run": 0,
        "queued-run": 0,
    }
