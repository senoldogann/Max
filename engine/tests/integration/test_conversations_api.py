"""Side chat endpoints use the existing device gate and SQLite history."""

from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore

PATH = "/v1/conversations"


@pytest.fixture
def api(tmp_path: Path) -> tuple[httpx.Client, ConversationStore]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    return cast(httpx.Client, client), ConversationStore(settings.database_path)


def test_lists_by_last_message_or_creation(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    first = store.create_conversation(None)
    store.add_message(first.id, "assistant", "Not the title")
    store.add_message(first.id, "user", "  Çay   planı ☕\nSecond line")
    empty = store.create_conversation(None)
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
            "display_title": "Çay planı ☕",
            "last_message_at": reply.created_at,
            "preview": "One two",
        },
        {
            "id": empty.id,
            "title": None,
            "created_at": empty.created_at,
            "approval_mode": "full_auto",
            "display_title": "New chat",
            "last_message_at": None,
            "preview": None,
        },
    ]


def test_searches_titles_and_all_messages(
    api: tuple[httpx.Client, ConversationStore],
) -> None:
    client, store = api
    old = store.create_conversation(None)
    store.add_message(old.id, "user", "ÇAY %_\nnotes")
    store.add_message(old.id, "assistant", "Newest: IŞIK in İSTANBUL")
    named = store.create_conversation("Çay plans")
    other = store.create_conversation("Other")
    with client:
        for query, want in [
            (" çay ", [named.id, old.id]),
            ("%_", [old.id]),
            ("notes", [old.id]),
            ("ışık", [old.id]),
            ("istanbul", [old.id]),
            ("never", []),
            (" \t ", [other.id, named.id, old.id]),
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
    path = f"{PATH}/{chat.id}"
    with client:
        invalid_auth = {"Authorization": "Bearer invalid"}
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
            "display_title": "Çay 🍵",
            "last_message_at": message.created_at,
            "preview": "History",
        }
        assert [row["id"] for row in client.get(PATH).json()] == [newer.id, chat.id]
        assert client.get(PATH, params={"query": "before"}).json() == []
        assert client.get(PATH, params={"query": "çay"}).json() == [renamed.json()]
        both = client.patch(path, json={"title": "Both", "approval_mode": "ask_risky"})
        assert (both.json()["title"], both.json()["approval_mode"]) == ("Both", "ask_risky")
        mode_only = client.patch(path, json={"approval_mode": "full_auto"}).json()
        assert (mode_only["title"], mode_only["approval_mode"]) == ("Both", "full_auto")
        created = client.post(PATH, json={})
        assert created.status_code == 201
        assert created.json()["display_title"] == "New chat"
