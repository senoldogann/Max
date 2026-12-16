"""Engine labels are explicit and terminal copy is projected without losing older clients."""

from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.agent.progress import SILENCE_MESSAGE
from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.responses import ErrorEvent, run_event_from_json
from maxd.api.run_limits import RunKind, timed_out_message
from maxd.providers.base import Error
from maxd.run_error_detail import error_detail
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.db import connect, initialize_database
from maxd.store.migrations import MIGRATIONS
from support.run_store import finish_run


def test_a_preexisting_exact_title_stays_owner_text_on_migration(tmp_path: Path) -> None:
    db = tmp_path / "maxd.sqlite3"
    with closing(connect(db)) as connection, connection:
        before_title_kind = 7
        for step in MIGRATIONS[:before_title_kind]:
            connection.executescript(step)
        connection.execute(f"PRAGMA user_version={before_title_kind}")
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            ("old", "Generate ideas", "2026-12-10T00:00:00+00:00"),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            ("m1", "old", "user", "Generate ideas", "2026-12-10T00:00:00+00:00"),
        )
    initialize_database(db)
    rows = ConversationStore(db).list_conversations(None)
    assert rows[0].display_title == "Generate ideas"
    assert rows[0].title_kind == "literal"


def test_rename_replaces_the_title_kind_even_when_the_english_text_matches(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    store = ConversationStore(settings.database_path)
    chat = store.engine_conversation("Tidy up memory", "memory_tidy")
    store.add_message(chat.id, "user", "Tidy up memory")
    token = DeviceTokenStore(settings.database_path).create_device_token("local")
    with cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    ) as client:
        # An engine conversation is out of the chat list (task 565); it
        # still reads and renames by id, as its Activity row opens it.
        assert client.get("/v1/conversations").json() == []
        before = client.get(f"/v1/conversations/{chat.id}").json()
        assert before["title_kind"] == "memory_tidy"
        assert before["display_title"] == "Tidy up memory"
        changed = client.patch(f"/v1/conversations/{chat.id}", json={"title": "Tidy up memory"})
        assert changed.status_code == 200 and changed.json()["title_kind"] == "literal"
        assert changed.json()["title"] == "Tidy up memory"
        assert client.get(f"/v1/conversations/{chat.id}").json()["title_kind"] == "literal"


def test_provider_mismatch_is_structured_in_activity_and_sse(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    title = ConversationStore(settings.database_path).create_conversation("Check in")
    runs = RunStore(settings.database_path)
    run = runs.create_run(title.id)
    legacy = "Schedule requires claude-subscription; Max is configured for scripted."
    finish_run(runs, run.id, Error("unavailable", legacy))
    token = DeviceTokenStore(settings.database_path).create_device_token("local")
    with cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    ) as client:
        item = client.get("/v1/activity?limit=10").json()[0]
        assert item["error_code"] == "unavailable"
        assert item["detail"] == legacy
        assert item["error_detail"] == {
            "kind": "schedule_provider_mismatch",
            "required_provider": "claude-subscription",
            "configured_provider": "scripted",
        }
        stream = client.get(f"/v1/runs/{run.id}/events")
        assert stream.status_code == 200 and legacy in stream.text
        assert "schedule_provider_mismatch" in stream.text


def test_a_non_engine_diagnostic_is_not_interpreted_as_a_template() -> None:
    message = "Schedule requires claude-subscription; Max is configured for not-a-provider."
    assert error_detail("unavailable", message, None) is None
    assert error_detail("transient", "Stopped by the owner.", None) is None
    event = run_event_from_json({"type": "error", "code": "transient", "message": "diagnostic"})
    assert isinstance(event, ErrorEvent)
    assert event.error_detail is None and event.message == "diagnostic"


def test_a_timed_out_run_carries_its_kind_as_a_copy_hint() -> None:
    kinds: tuple[RunKind, ...] = ("chat", "scheduled", "tidy", "text_job")
    for kind in kinds:
        detail = error_detail("timed_out", timed_out_message(kind), None)
        assert detail is not None and detail.kind == f"timed_out_{kind}"
    # A provider's own timeout text is not an engine template.
    assert error_detail("timed_out", "Timed out: the reply took too long.", None) is None


def test_a_silent_run_carries_its_own_copy_hint() -> None:
    """Found in the task 339 round-2 review: the silence watch ends a run
    as ``timed_out`` with its own text, which mapped to no detail kind,
    so the apps could only word it as a generic timeout."""
    detail = error_detail("timed_out", SILENCE_MESSAGE, None)
    assert detail is not None and detail.kind == "timed_out_silent"


def test_only_the_original_engine_messages_get_copy_hints(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    store = ConversationStore(settings.database_path)
    literal = store.create_conversation("Generate ideas")
    ideas = store.engine_conversation("Generate ideas", "ideas")
    for chat in (literal, ideas):
        _ = store.add_message(chat.id, "user", "Generate ideas")
        _ = store.add_message(chat.id, "assistant", "Ideas are ready to review.")
    _ = store.add_message(ideas.id, "user", "Generate ideas")
    _ = store.add_message(ideas.id, "assistant", "Ideas are ready to review.")
    token = DeviceTokenStore(settings.database_path).create_device_token("local")
    with cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    ) as client:
        for index, chat in enumerate((literal, ideas)):
            path = f"/v1/conversations/{chat.id}"
            messages = client.get(f"{path}/messages").json()
            hints = [message.get("text_kind") for message in messages]
            assert hints == (
                [None, None] if index == 0 else ["ideas_prompt", "ideas_ready", None, None]
            )
        assert all("preview_kind" not in row for row in client.get("/v1/conversations").json())
        renamed = client.patch(f"/v1/conversations/{ideas.id}", json={"title": "Generate ideas"})
        assert renamed.status_code == 200 and renamed.json()["title_kind"] == "literal"
        messages = client.get(f"/v1/conversations/{ideas.id}/messages").json()
        assert all("text_kind" not in message for message in messages)
