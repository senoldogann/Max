"""The Feed lists only finished scheduled runs and ties replies to their run."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.providers.base import Done, Error, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore, connect, db, migrations
from maxd.store.feed import list_feed
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from support.run_store import finish_run


def _seed(
    tmp_path: Path,
) -> tuple[Settings, httpx.Client, dict[str, str], ScheduleStore, ScheduleOut, Run, RunStore]:
    """One finished scheduled run, with a later chat message and an unrelated run."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    runs = RunStore(settings.database_path)
    conversations = ConversationStore(settings.database_path)
    schedules = ScheduleStore(settings.database_path)
    now = datetime.now(UTC)
    spec = ScheduleSpec(prompt="Review weekly notes", kind="cron", cron="0 10 * * 1")
    schedule = schedules.create(spec, now)
    scheduled = enqueue(
        settings.database_path,
        MessageRun(None, spec.prompt, spec.provider, "full_auto", DueSlot(schedule, now)),
    )
    assert scheduled is not None
    runs.append_event(scheduled.id, TextDelta("The original "))
    runs.append_event(scheduled.id, TextDelta("reply.\nNext line."))
    finish_run(runs, scheduled.id, Done())
    conversations.add_message(scheduled.require_conversation_id(), "assistant", "A later reply")
    unrelated = runs.create_run(scheduled.conversation_id)
    finish_run(runs, unrelated.id, Done())
    client = cast(httpx.Client, TestClient(app))
    auth = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    return settings, client, auth, schedules, schedule, scheduled, runs


def test_feed_uses_the_scheduled_reply_not_the_latest_chat_message(tmp_path: Path) -> None:
    settings, client, auth, schedules, schedule, scheduled, runs = _seed(tmp_path)
    now = datetime.now(UTC)
    updated = schedules.get(schedule.id)
    assert updated is not None
    pending = enqueue(
        settings.database_path,
        MessageRun(
            None,
            "Review weekly notes",
            "claude-subscription",
            "full_auto",
            DueSlot(updated, now + timedelta(days=7)),
        ),
    )
    assert pending is not None
    assert client.get("/v1/feed?limit=1").status_code == 401
    first = client.get("/v1/feed?limit=1", headers=auth)
    assert first.status_code == 200
    finished = runs.get_run(scheduled.id)
    assert finished is not None
    assert first.json() == [
        {
            "id": scheduled.id,
            "schedule_id": schedule.id,
            "title": "Review weekly notes",
            "title_kind": "prompt",
            "summary": "The original reply. Next line.",
            "error_code": None,
            "error_detail": None,
            "status": "done",
            "finished_at": finished.finished_at,
            "conversation_id": scheduled.conversation_id,
        }
    ]
    finish_run(runs, pending.id, Error("interrupted", "Stopped by the owner."))
    newest = client.get("/v1/feed?limit=1", headers=auth).json()
    assert [item["id"] for item in newest] == [pending.id]
    assert newest[0]["status"] == "interrupted"
    assert newest[0]["summary"] == "Stopped by the owner."
    assert newest[0]["error_code"] == "interrupted"
    assert newest[0]["error_detail"]["kind"] == "owner_stopped"
    assert newest[0]["title_kind"] == "prompt"


def test_feed_names_the_fallback_when_the_prompt_is_gone(tmp_path: Path) -> None:
    settings, client, auth, schedules, schedule, scheduled, _runs = _seed(tmp_path)
    # fallback for older clients and names it for the apps.
    schedules.delete(schedule.id)
    with connect(settings.database_path) as db:
        db.execute("DELETE FROM messages WHERE conversation_id = ?", (scheduled.conversation_id,))
    orphaned = client.get("/v1/feed?limit=1", headers=auth).json()
    assert [item["id"] for item in orphaned] == [scheduled.id]
    assert orphaned[0]["title"] == "Scheduled work"
    assert orphaned[0]["title_kind"] == "scheduled"


def test_feed_title_is_the_runs_own_message_not_a_neighbours(tmp_path: Path) -> None:
    """In a home chat owner messages sit around the scheduled turn
    (task 566); the title is the run's stored message by run_id, even
    when an owner message shares its timestamp and the schedule's
    prompt has since changed."""
    _settings, client, auth, schedules, schedule, scheduled, runs = _seed(tmp_path)
    finished = runs.get_run(scheduled.id)
    assert finished is not None
    with connect(schedules.database_path) as db:
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('owner-neighbour', ?, 'user', 'Owner words', ?)",
            (scheduled.conversation_id, finished.created_at),
        )
        db.execute("UPDATE schedules SET prompt = 'Changed later' WHERE id = ?", (schedule.id,))
    [item] = client.get("/v1/feed?limit=1", headers=auth).json()
    assert item["title"] == "Review weekly notes"
    assert item["title_kind"] == "prompt"


def test_feed_titles_survive_a_version_22_upgrade_edit_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #428 review N3: version 22 stored a scheduled run's prompt
    with no run_id, so matching the title by run_id alone fell back
    to the live schedule: an edit renamed finished runs and a delete
    left them titled "Scheduled work"."""
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:22])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        for name, prompt, finished in (
            ("edited", "Original brief", "2026-12-12T09:01:00+00:00"),
            ("deleted", "Deleted brief", "2026-12-11T09:01:00+00:00"),
        ):
            stamp = finished.replace("09:01", "09:00")
            connection.execute(
                "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
                (f"chat-{name}", prompt, stamp),
            )
            connection.execute(
                "INSERT INTO schedules (id, prompt, kind, cron, timezone, needs_desktop,"
                " approval_mode, provider, enabled, created_at) VALUES"
                " (?, ?, 'cron', '0 9 * * *', 'Europe/Helsinki', 0, 'ask_risky',"
                " 'claude-subscription', 1, ?)",
                (f"s-{name}", prompt, stamp),
            )
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at, finished_at,"
                " schedule_id) VALUES (?, ?, 'done', ?, ?, ?)",
                (f"r-{name}", f"chat-{name}", stamp, finished, f"s-{name}"),
            )
            # The version 22 shape: the prompt carries no run_id and
            # shares the run's exact creation timestamp.
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at)"
                " VALUES (?, ?, 'user', ?, ?)",
                (f"m-{name}", f"chat-{name}", prompt, stamp),
            )
            connection.execute(
                "INSERT INTO run_events (run_id, type, data, created_at)"
                " VALUES (?, 'text_delta', ?, ?)",
                (f"r-{name}", '{"type": "text_delta", "text": "Done."}', finished),
            )
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute("UPDATE schedules SET prompt = 'Edited brief' WHERE id = 's-edited'")
        connection.execute("DELETE FROM schedules WHERE id = 's-deleted'")

    titles = {item.id: (item.title, item.title_kind) for item in list_feed(path, 10)}
    assert titles == {
        "r-edited": ("Original brief", "prompt"),
        "r-deleted": ("Deleted brief", "prompt"),
    }
