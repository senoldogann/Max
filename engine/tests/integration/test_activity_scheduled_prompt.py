"""Scheduled activity rows keep each run's own prompt (task 773).

Found in dot's audit of main d7a237a5 (msg 6912, finding 4): the activity
feed preferred the live schedule prompt, so editing a schedule renamed
its running and past runs, and a restart showed the edited prompt though
the run received the old one. The run's linked message is immutable and
wins; the live schedule prompt is only the fallback when no own message
is left.
"""

from datetime import UTC, datetime
from pathlib import Path

from maxd.activity import RESTARTED_TITLE
from maxd.providers.base import Error
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore, db
from maxd.store.activity import ActivityStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from support.run_store import finish_run

_PROMPT_A = "Check the inbox every morning"
_PROMPT_B = "Edited schedule prompt"


def _scheduled(tmp_path: Path) -> tuple[Settings, str, str]:
    """A due schedule, its queued run and its linked scheduled message."""
    settings = Settings(data_dir=tmp_path)
    db.initialize_database(settings.database_path)
    now = datetime.now(UTC)
    spec = ScheduleSpec(prompt=_PROMPT_A, kind="cron", cron="0 9 * * *")
    schedule = ScheduleStore(settings.database_path).create(spec, now)
    run = enqueue(
        settings.database_path,
        MessageRun(None, spec.prompt, spec.provider, "full_auto", DueSlot(schedule, now)),
    )
    assert run is not None
    with db.connect(settings.database_path) as connection, connection:
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('owner-neighbour', ?, 'user', 'Owner words', ?)",
            (run.conversation_id, run.created_at),
        )
        connection.execute("UPDATE schedules SET prompt = ? WHERE id = ?", (_PROMPT_B, schedule.id))
    return settings, schedule.id, run.id


def test_a_running_scheduled_row_keeps_its_own_prompt_after_the_schedule_is_edited(
    tmp_path: Path,
) -> None:
    settings, _schedule, run_id = _scheduled(tmp_path)
    [row] = [
        item
        for item in ActivityStore(settings.database_path).list_items_with_running(10)
        if item.id == run_id
    ]
    assert row.state == "running"
    assert row.title == _PROMPT_A
    assert row.title_kind == "prompt"


def test_a_restarted_scheduled_row_shows_the_prompt_the_run_received(tmp_path: Path) -> None:
    settings, _schedule, run_id = _scheduled(tmp_path)
    finish_run(RunStore(settings.database_path), run_id, Error("interrupted", INTERRUPTED_MESSAGE))
    [row] = ActivityStore(settings.database_path).list_items(10)
    assert row.kind == "interrupted"
    assert row.title == RESTARTED_TITLE
    assert row.detail == _PROMPT_A


def test_a_legacy_scheduled_row_keeps_its_unlinked_prompt_after_an_edit(tmp_path: Path) -> None:
    """Version 22 stored the prompt as an unlinked message at the run's
    exact stamp in its own schedule conversation; editing the schedule
    still cannot rename the finished run."""
    settings = Settings(data_dir=tmp_path)
    path = settings.database_path
    db.initialize_database(path)
    stamp = "2026-12-12T09:00:00+00:00"
    with db.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at, kind) VALUES (?, ?, ?, 'schedule')",
            ("legacy-chat", _PROMPT_A, stamp),
        )
        connection.execute(
            "INSERT INTO schedules (id, prompt, kind, cron, timezone, needs_desktop,"
            " approval_mode, provider, enabled, created_at) VALUES"
            " ('s-legacy', ?, 'cron', '0 9 * * *', 'Europe/Helsinki', 0, 'ask_risky',"
            " 'claude-subscription', 1, ?)",
            (_PROMPT_A, stamp),
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, finished_at, schedule_id)"
            " VALUES ('r-legacy', 'legacy-chat', 'done', ?, ?, 's-legacy')",
            (stamp, "2026-12-12T09:01:00+00:00"),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m-legacy', 'legacy-chat', 'user', ?, ?)",
            (_PROMPT_A, stamp),
        )
        connection.execute("UPDATE schedules SET prompt = ? WHERE id = 's-legacy'", (_PROMPT_B,))
    [row] = ActivityStore(path).list_items(10)
    assert row.id == "r-legacy"
    assert row.title == _PROMPT_A
    assert row.title_kind == "prompt"


def test_a_scheduled_row_with_no_own_message_falls_back_to_the_schedule_prompt(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    path = settings.database_path
    db.initialize_database(path)
    stamp = "2026-12-12T09:00:00+00:00"
    with db.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at, kind) VALUES (?, ?, ?, 'schedule')",
            ("empty-chat", "Empty", stamp),
        )
        connection.execute(
            "INSERT INTO schedules (id, prompt, kind, cron, timezone, needs_desktop,"
            " approval_mode, provider, enabled, created_at) VALUES"
            " ('s-empty', ?, 'cron', '0 9 * * *', 'Europe/Helsinki', 0, 'ask_risky',"
            " 'claude-subscription', 1, ?)",
            (_PROMPT_A, stamp),
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, finished_at, schedule_id)"
            " VALUES ('r-empty', 'empty-chat', 'done', ?, ?, 's-empty')",
            (stamp, "2026-12-12T09:01:00+00:00"),
        )
    [row] = ActivityStore(path).list_items(10)
    assert row.title == _PROMPT_A
