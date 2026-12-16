"""Task 333 review fixes: resume and scheduled retry edge cases.

Each case was found in the independent review of PR 491 (review-491-r1).
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import Done, TextDelta
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore, connect
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_scheduled_retry, create_retry_run, pending_retries
from support.attachments import pdf
from support.attachments_api import client_for, go_provider, upload
from support.run_resume import (
    DUE,
    NOW,
    TurnProvider,
    headers,
    launcher_for,
    runs_of,
    wait_for,
    wait_idle,
)
from support.waits import HANG_GUARD_SECONDS


def _cut_off_slot(settings: Settings, provider: str | None = None, at: datetime = DUE) -> str:
    """A scheduled run in its home chat, stored and then cut off by a restart."""
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=at), NOW
    )
    record = enqueue(
        settings.database_path,
        MessageRun(
            None,
            schedule.prompt,
            provider or schedule.provider,
            schedule.approval_mode,
            DueSlot(schedule, at),
        ),
    )
    assert record is not None
    RunStore(settings.database_path).interrupt_run(record.id, INTERRUPTED_MESSAGE)
    return record.id


def _conversation_of(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.require_conversation_id()


def test_scheduled_retry_skips_when_the_chat_moved_on(tmp_path: Path) -> None:
    """review-491-r1 finding 1: the retry re-ran the old task after newer work."""
    settings = Settings(data_dir=tmp_path)
    original = _cut_off_slot(settings)
    due = datetime.now(UTC) - timedelta(seconds=1)
    assert claim_scheduled_retry(settings.database_path, original, "note", due)
    # Within the delay the owner writes in the same chat: newer work.
    with connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES"
            " ('later', ?, 'done', ?)",
            (_conversation_of(settings, original), NOW.isoformat()),
        )
    assert create_retry_run(settings.database_path, original) == ("skipped", None)
    assert [run_id for run_id, _, _ in runs_of(settings)] == [original, "later"]
    # The claim is spent, with the reason, so nothing re-arms it.
    assert pending_retries(settings.database_path) == []
    with connect(settings.database_path) as db:
        row = db.execute(
            "SELECT new_run_id, skipped FROM run_resumes WHERE original_run_id = ?",
            (original,),
        ).fetchone()
    assert tuple(row) == (None, "chat_moved_on")


def test_go_chat_resume_is_refused_without_spending_the_claim(tmp_path: Path) -> None:
    """review-491-r1 finding 2: a Go resume failed at once and used up the claim."""
    settings = Settings(data_dir=tmp_path)
    hanging = TurnProvider([None])
    with client_for(settings, hanging) as client:
        chat = client.post("/v1/conversations", json={}).json()["id"]
        run_id = client.post(
            f"/v1/conversations/{chat}/messages", json={"text": "send the report"}
        ).json()["run_id"]
        wait_for(lambda: bool(hanging.calls), "provider start")
    # The run was a Go run: Max is now started with Go, as it was then.
    with connect(settings.database_path) as db:
        db.execute("UPDATE runs SET provider = 'opencode-go' WHERE id = ?", (run_id,))
    go_settings = Settings(data_dir=tmp_path, provider="opencode-go")
    bodies: list[bytes] = []
    with client_for(go_settings, go_provider(bodies)) as client:
        messages = client.get(f"/v1/conversations/{chat}/messages").json()
        assert messages[0]["failure"]["code"] == "interrupted"
        assert messages[0]["failure"]["can_resume"] is False
        activity = client.get("/v1/activity", params={"limit": 10}).json()
        assert next(item for item in activity if item["id"] == run_id)["can_resume"] is False
        assert client.post(f"/v1/runs/{run_id}/resume").status_code == 409
    with connect(settings.database_path) as db:
        assert db.execute("SELECT count(*) FROM run_resumes").fetchone()[0] == 0
    assert bodies == []


def test_go_scheduled_run_is_not_retried(tmp_path: Path) -> None:
    """review-491-r1 finding 2: a Go retry would run with an empty prompt."""
    settings = Settings(data_dir=tmp_path, provider="opencode-go")
    _cut_off_slot(settings, provider="opencode-go", at=datetime.now(UTC))

    async def scenario() -> None:
        retry = ScheduledRetry(
            settings.database_path,
            provider="opencode-go",
            delay_seconds=0.0,
            scheduled_limit=2,
            advance=lambda conversation_id: None,
            track=lambda run_id, schedule_id: None,
            paused=lambda: False,
            now=lambda: datetime.now(UTC),
            reservations=lambda: (),
        )
        retry.startup()
        retry.close()

    asyncio.run(scenario())
    with connect(settings.database_path) as db:
        assert db.execute("SELECT count(*) FROM run_resumes").fetchone()[0] == 0


def test_go_never_starts_a_claimed_retry_with_an_empty_prompt(tmp_path: Path) -> None:
    """review-491-r1 finding 2: a claim left by an older build ran Go with no prompt."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path, provider="opencode-go")
        original = _cut_off_slot(settings, provider="opencode-go")
        # Due before the launcher's pinned clock (task 781), not the wall clock.
        assert claim_scheduled_retry(settings.database_path, original, "note", NOW)
        bodies: list[bytes] = []
        launcher = launcher_for(settings, go_provider(bodies), retry_seconds=0.01)  # pyright: ignore[reportArgumentType]
        launcher.resume_queue()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(runs_of(settings)) < 2 or runs_of(settings)[1][1] not in ("done", "error"):
                await asyncio.sleep(0.01)
        await wait_idle(launcher)
        await launcher.close()
        assert runs_of(settings)[1][1] == "error"
        assert bodies == []

    asyncio.run(scenario())


def test_a_cut_off_resume_shows_its_own_failure_and_resume(tmp_path: Path) -> None:
    """Task 782, audit of d7a237a5: history offered Resume on the spent original run."""
    settings = Settings(data_dir=tmp_path)
    first = TurnProvider([None])
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    with cast(httpx.Client, TestClient(create_app(settings, first), headers=headers(token))) as c:
        chat = c.post("/v1/conversations", json={}).json()["id"]
        path = f"/v1/conversations/{chat}/messages"
        original = c.post(path, json={"text": "go"}).json()["run_id"]
        wait_for(lambda: bool(first.calls), "provider start")
    second = TurnProvider([None])
    with cast(httpx.Client, TestClient(create_app(settings, second), headers=headers(token))) as c:
        [owner] = c.get(path).json()
        assert owner["run_id"] == original
        resumed = c.post(f"/v1/runs/{owner['run_id']}/resume")
        assert resumed.status_code == 201
        wait_for(lambda: bool(second.calls), "resume start")
    third = TurnProvider([[TextDelta("Done at last."), Done()]])
    with cast(httpx.Client, TestClient(create_app(settings, third), headers=headers(token))) as c:
        [failed] = c.get(path).json()
        assert failed["role"] == "user" and failed["id"] == owner["id"]
        assert failed["text"] == "go" and failed["created_at"] == owner["created_at"]
        assert failed["run_state"] == "error" and failed["failure"]["code"] == "interrupted"
        assert failed["failure"]["can_resume"] is True
        assert c.post(f"/v1/runs/{original}/resume").status_code == 409
        # A reconnected client knows only the run id from the reloaded message.
        retry = f"/v1/runs/{failed['run_id']}/resume"
        recovered = c.post(retry)
        assert recovered.status_code == 201, recovered.text
        assert failed["run_id"] == resumed.json()["run_id"]
        wait_for(lambda: len(c.get(path).json()) == 2, "resume reply in history")
        assert c.post(retry).status_code == 409
        # The admission identity did not change, even after two resumes.
        by_id = f"{path}/{owner['id']}"
        assert c.put(by_id, json={"text": "go"}).json()["run_id"] == original
        assert c.put(by_id, json={"text": "changed"}).status_code == 409
        done, reply = c.get(path).json()
        assert done["id"] == owner["id"] and done["text"] == "go"
        assert done["run_id"] == reply["run_id"] == recovered.json()["run_id"]
        assert done["run_state"] == "done" and done["failure"] is None
        assert reply["role"] == "assistant" and reply["text"] == "Done at last."
        assert len(third.calls) == 1


def test_a_running_resume_replaces_the_original_error_on_reload(tmp_path: Path) -> None:
    """Task 782: on reload the apps followed the spent run instead of its live resume."""
    settings = Settings(data_dir=tmp_path)
    first = TurnProvider([None])
    with client_for(settings, first) as client:
        chat = client.post("/v1/conversations", json={}).json()["id"]
        path = f"/v1/conversations/{chat}/messages"
        client.post(path, json={"text": "go"})
        wait_for(lambda: bool(first.calls), "provider start")
    second = TurnProvider([None])
    with client_for(settings, second) as client:
        [owner] = client.get(path).json()
        resumed = client.post(f"/v1/runs/{owner['run_id']}/resume")
        assert resumed.status_code == 201
        wait_for(lambda: bool(second.calls), "resume start")
        [running] = client.get(path).json()
        assert running["id"] == owner["id"]
        assert running["run_id"] == resumed.json()["run_id"] != owner["run_id"]
        assert running["run_state"] == "running" and running["failure"] is None


def test_a_resumed_chat_run_sees_the_original_attachments(tmp_path: Path) -> None:
    """review-491-r1 finding 4: a resumed run got only stubs of the owner's files."""
    settings = Settings(data_dir=tmp_path)
    first = TurnProvider([None])
    with client_for(settings, first) as client:
        chat = client.post("/v1/conversations", json={}).json()["id"]
        file_id = upload(client, chat, pdf(1), "report.pdf")
        run_id = client.post(
            f"/v1/conversations/{chat}/messages",
            json={"text": "summarize this", "attachment_ids": [file_id]},
        ).json()["run_id"]
        wait_for(lambda: bool(first.calls), "provider start")
    assert first.calls[0][0][-1].attachments[0].data is not None
    resumed = TurnProvider([[TextDelta("Summary."), Done()]])
    with client_for(settings, resumed) as client:
        assert client.post(f"/v1/runs/{run_id}/resume").status_code == 201
        wait_for(lambda: bool(resumed.calls), "resume start")
    history = resumed.calls[0][0]
    [owner] = [turn for turn in history if turn.attachments]
    assert owner.attachments[0].data is not None
