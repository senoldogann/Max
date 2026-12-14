"""The Feed lists only finished scheduled runs and ties replies to their run."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.providers.base import Done, Error, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore, connect
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue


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
    runs.append_event(scheduled.id, Done())
    runs.finish_run(scheduled.id, "done")
    conversations.add_message(scheduled.conversation_id, "assistant", "A later reply")
    unrelated = runs.create_run(scheduled.conversation_id)
    runs.finish_run(unrelated.id, "done")
    client = cast(httpx.Client, TestClient(app))
    auth = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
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
    runs.append_event(pending.id, Error("interrupted", "Stopped by the owner."))
    runs.finish_run(pending.id, "error")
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
