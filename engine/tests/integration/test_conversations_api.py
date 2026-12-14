"""Side chat endpoints use the existing device gate and SQLite history."""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import Conversation, ConversationStore, DeviceTokenStore, RunStore, connect
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue

PATH = "/v1/conversations"


@pytest.fixture
def api(tmp_path: Path) -> tuple[httpx.Client, ConversationStore]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = TestClient(app, headers={"X-Max-API": "4", "Authorization": f"Bearer {token}"})
    return cast(httpx.Client, client), ConversationStore(settings.database_path)


def test_lists_by_last_message_newest_first(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    first = store.create_conversation(None)
    store.add_message(first.id, "assistant", "Not the title")
    store.add_message(first.id, "user", "  Çay   planı ☕\nSecond line")
    # A chat with no messages is not listed: it has nothing to show.
    store.create_conversation(None)
    reply = store.add_message(first.id, "assistant", "One\n two")
    with client:
        response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == [
        {
            "id": first.id,
            "title": None,
            "created_at": first.created_at,
            "approval_mode": "full_auto",
            "origin": "chat",
            "title_kind": "literal",
            "display_title": "Çay planı ☕",
            "pinned": False,
            "last_message_at": reply.created_at,
            "preview": "One two",
        },
    ]


def test_empty_conversations_are_not_listed_or_searched(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    empty = store.create_conversation("Never sent")
    used = store.create_conversation("Used")
    store.add_message(used.id, "user", "Hello")
    with client:
        assert [row["id"] for row in client.get(PATH).json()] == [used.id]
        assert client.get(PATH, params={"query": "never"}).json() == []
        # The empty conversation is still there: it opens by id and takes
        # a rename, so a client holding its id is never stranded.
        assert client.get(f"{PATH}/{empty.id}/messages").json() == []
        # The apps read a chat's approval mode from it when they open it.
        opened = client.get(f"{PATH}/{empty.id}")
        assert opened.status_code == 200
        assert opened.json()["approval_mode"] == "full_auto"
        assert opened.json()["last_message_at"] is None
        assert client.get(f"{PATH}/missing").status_code == 404
        renamed = client.patch(f"{PATH}/{empty.id}", json={"title": "Later"})
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Later"


def test_searches_titles_and_all_messages(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    old = store.create_conversation(None)
    store.add_message(old.id, "user", "ÇAY %_\nnotes")
    store.add_message(old.id, "assistant", "Newest: IŞIK in İSTANBUL")
    named = store.create_conversation("Çay plans")
    store.add_message(named.id, "user", "Plan the çay")
    # An empty conversation: it matches nothing, not even a blank query.
    store.create_conversation("Other")
    with client:
        for query, want in [
            (" çay ", [named.id, old.id]),
            ("%_", [old.id]),
            ("notes", [old.id]),
            ("ışık", [old.id]),
            ("istanbul", [old.id]),
            ("never", []),
            (" \t ", [named.id, old.id]),
        ]:
            response = client.get(PATH, params={"query": query})
            assert response.status_code == 200
            assert [row["id"] for row in response.json()] == want


def test_rename_keeps_activity_and_requires_device_auth(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    chat = store.create_conversation("Before")
    message = store.add_message(chat.id, "user", "History")
    newer = store.create_conversation("Newer")
    store.add_message(newer.id, "user", "Newer")
    path = f"{PATH}/{chat.id}"
    with client:
        invalid_auth = {"X-Max-API": "4", "Authorization": "Bearer invalid"}
        assert client.get(PATH, headers=invalid_auth).status_code == 401
        assert client.patch(path, json={"title": "New"}, headers=invalid_auth).status_code == 401
        invalid = [{"title": " \t"}, {"title": "x" * 121}, {"title": 3}, {}]
        invalid += [{"title": None}, {"approval_mode": "never"}, {"title": "A", "color": "red"}]
        for body in invalid:
            assert client.patch(path, json=body).status_code == 422
        assert client.patch(f"{PATH}/missing", json={"title": "New"}).status_code == 404
        renamed = client.patch(path, json={"title": "  Çay 🍵  "})
        assert renamed.status_code == 200
        assert renamed.json() == {
            "id": chat.id,
            "title": "Çay 🍵",
            "created_at": chat.created_at,
            "approval_mode": "full_auto",
            "origin": "chat",
            "title_kind": "literal",
            "display_title": "Çay 🍵",
            "pinned": False,
            "last_message_at": message.created_at,
            "preview": "History",
        }
        assert [row["id"] for row in client.get(PATH).json()] == [newer.id, chat.id]
        assert client.get(PATH, params={"query": "before"}).json() == []
        assert client.get(PATH, params={"query": "çay"}).json() == [renamed.json()]
        both = client.patch(path, json={"title": "Both", "approval_mode": "ask_risky"})
        assert (both.json()["title"], both.json()["approval_mode"]) == ("Both", "ask_risky")
        # Loosening back to Full Auto without a device proof is refused
        # and changes nothing (docs/device-proof.md section 4).
        refused = client.patch(path, json={"approval_mode": "full_auto"})
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "needs_device_proof"
        rows = {row["id"]: row for row in client.get(PATH).json()}
        assert rows[chat.id]["approval_mode"] == "ask_risky"
        created = client.post(PATH, json={})
        assert created.status_code == 201
        assert created.json()["display_title"] is None
        assert created.json()["origin"] == "chat"


def test_pinned_chats_come_first_and_patch_toggles_the_pin(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    old = store.create_conversation("Old")
    store.add_message(old.id, "user", "Old")
    new = store.create_conversation("New")
    store.add_message(new.id, "user", "New")
    path = f"{PATH}/{old.id}"
    with client:
        assert [row["id"] for row in client.get(PATH).json()] == [new.id, old.id]
        assert all(row["pinned"] is False for row in client.get(PATH).json())
        pinned = client.patch(path, json={"pinned": True})
        assert pinned.status_code == 200
        assert pinned.json()["pinned"] is True
        # A pinned chat lists first even though its last message is older,
        # and being pinned does not move its activity time.
        rows = client.get(PATH).json()
        assert [row["id"] for row in rows] == [old.id, new.id]
        assert client.get(f"{PATH}/{old.id}").json()["pinned"] is True
        assert client.patch(path, json={"pinned": "yes"}).status_code == 422
        assert client.patch(f"{PATH}/missing", json={"pinned": True}).status_code == 404
        unpinned = client.patch(path, json={"pinned": False})
        assert unpinned.json()["pinned"] is False
        assert [row["id"] for row in client.get(PATH).json()] == [new.id, old.id]
        # Pinning may ride along with a rename or a tightening.
        both = client.patch(path, json={"title": "Both", "pinned": True})
        assert (both.json()["title"], both.json()["pinned"]) == ("Both", True)


def test_a_loosening_with_a_pin_changes_nothing(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    chat = store.create_conversation("Guarded")
    store.add_message(chat.id, "user", "Guarded")
    path = f"{PATH}/{chat.id}"
    with client:
        assert client.patch(path, json={"approval_mode": "ask_risky"}).status_code == 200
        refused = client.patch(path, json={"approval_mode": "full_auto", "pinned": True})
        assert refused.status_code == 422
        row = client.get(path).json()
        assert row["approval_mode"] == "ask_risky"
        assert row["pinned"] is False


def test_origin_is_scheduled_only_for_a_scheduled_slots_conversation(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    chat = store.create_conversation("Mine")
    store.add_message(chat.id, "user", "Mine")
    # A later ordinary run in the owner's chat keeps it a chat.
    RunStore(store.database_path).create_run(chat.id)
    at = datetime.fromisoformat("2026-12-10T09:00:00Z")
    schedule = ScheduleStore(store.database_path).create(
        ScheduleSpec(prompt="Summarize", kind="once", run_at=at, approval_mode="full_auto"),
        datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
    )
    scheduled_run = enqueue(
        store.database_path,
        MessageRun(None, schedule.prompt, schedule.provider, "full_auto", DueSlot(schedule, at)),
    )
    assert scheduled_run is not None
    with client:
        rows = client.get(PATH).json()
    assert {row["id"]: row["origin"] for row in rows} == {
        chat.id: "chat",
        scheduled_run.conversation_id: "scheduled",
    }
    # A scheduled conversation has no stored title: the list shows the
    # schedule's prompt, and the apps show their localized fallback when
    # there is no prompt left.
    scheduled_row = next(row for row in rows if row["id"] == scheduled_run.conversation_id)
    assert scheduled_row["title"] is None
    assert scheduled_row["display_title"] == "Summarize"
    # The store reads the same origin back for one conversation.
    assert store.get_conversation(chat.id) is not None
    assert store.get_conversation(scheduled_run.conversation_id) is not None
    origins = {summary.id: summary.origin for summary in store.list_conversations(None)}
    assert origins == {chat.id: "chat", scheduled_run.conversation_id: "scheduled"}


def test_a_legacy_scheduled_title_reads_as_no_title(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    at = datetime.fromisoformat("2026-12-10T09:00:00Z")
    schedule = ScheduleStore(store.database_path).create(
        ScheduleSpec(prompt="Summarize", kind="once", run_at=at, approval_mode="full_auto"),
        datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
    )
    scheduled_run = enqueue(
        store.database_path,
        MessageRun(None, schedule.prompt, schedule.provider, "full_auto", DueSlot(schedule, at)),
    )
    assert scheduled_run is not None
    # A row the scheduler used to name "Scheduled work" still sits in the store.
    with connect(store.database_path) as db:
        db.execute(
            "UPDATE conversations SET title = ? WHERE id = ?",
            ("Scheduled work", scheduled_run.conversation_id),
        )
    with client:
        [row] = client.get(PATH).json()
    assert row["title"] is None
    assert row["display_title"] == "Summarize"


def test_delete_removes_the_chat_and_everything_that_belongs_to_it(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    chat = store.create_conversation("Delete me")
    other = store.create_conversation("Keep me")
    store.add_message(other.id, "user", "Keep me")
    stamp = "2026-12-11T00:00:00+00:00"
    with connect(store.database_path) as db:
        db.execute(
            # prompt_version is migration 19; it must go with the run row.
            "INSERT INTO runs (id, conversation_id, status, created_at, finished_at,"
            " prompt_version) VALUES ('run-1', ?, 'done', ?, ?, 1)",
            (chat.id, stamp, stamp),
        )
        db.execute(
            # items_json/items_schema are migration 18; they go with the row.
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
            " items_json, items_schema)"
            " VALUES ('msg-1', ?, 'user', 'Delete me', ?, 'run-1', '[]', 1)",
            (chat.id, stamp),
        )
        db.execute(
            "INSERT INTO run_events (run_id, type, data, created_at)"
            " VALUES ('run-1', 'done', '{}', ?)",
            (stamp,),
        )
        db.execute(
            "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
            " target_json, status, created_at)"
            " VALUES ('approval-1', 'run-1', 'browser_act', 'send', '[\"send\"]', 'Send',"
            " '{}', 'allowed', ?)",
            (stamp,),
        )
    with client:
        assert client.delete(f"{PATH}/missing").status_code == 404
        deleted = client.delete(f"{PATH}/{chat.id}")
        assert deleted.status_code == 204
        assert deleted.content == b""
        assert [row["id"] for row in client.get(PATH).json()] == [other.id]
        assert client.get(f"{PATH}/{chat.id}").status_code == 404
        assert client.delete(f"{PATH}/{chat.id}").status_code == 404
    with connect(store.database_path) as db:
        for table, where in (
            ("conversations", "id = ?"),
            ("messages", "conversation_id = ? OR run_id = 'run-1'"),
            ("runs", "conversation_id = ?"),
            ("run_events", "run_id = 'run-1' AND ? IS NOT NULL"),
            ("approvals", "run_id = 'run-1' AND ? IS NOT NULL"),
        ):
            count = db.execute(
                f"SELECT count(*) FROM {table} WHERE {where}", (chat.id,)
            ).fetchone()[0]
            assert count == 0, table
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_delete_refuses_a_chat_with_a_queued_or_running_run(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    stamp = "2026-12-11T00:00:00+00:00"
    chats: list[Conversation] = []
    for status in ("queued", "running"):
        chat = store.create_conversation(status)
        store.add_message(chat.id, "user", status)
        with connect(store.database_path) as db:
            db.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
                (f"run-{status}", chat.id, status, stamp),
            )
        chats.append(chat)
    with client:
        for chat in chats:
            refused = client.delete(f"{PATH}/{chat.id}")
            assert refused.status_code == 409
            assert client.get(f"{PATH}/{chat.id}").status_code == 200
    with connect(store.database_path) as db:
        # Refused means untouched: the run and its message are still there.
        for chat in chats:
            assert db.execute(
                "SELECT count(*) FROM runs WHERE conversation_id = ?", (chat.id,)
            ).fetchone() == (1,)
            assert db.execute(
                "SELECT count(*) FROM messages WHERE conversation_id = ?", (chat.id,)
            ).fetchone() == (1,)
