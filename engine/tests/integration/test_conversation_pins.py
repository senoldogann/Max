"""Conversation pins are durable optional API 3 state (task 462)."""

from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore

PATH = "/v1/conversations"


def test_pins_persist_and_sort_ahead_of_newer_matching_chats(
    tmp_path: Path,
) -> None:
    """Task 462: a pin reorders the list without changing the existing API version."""
    settings = Settings(data_dir=tmp_path)
    store = ConversationStore(settings.database_path)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(
        httpx.Client,
        TestClient(
            create_app(settings, None),
            headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
        ),
    )
    first = store.create_conversation("Shared first")
    store.add_message(first.id, "user", "First")
    second = store.create_conversation("Shared second")
    store.add_message(second.id, "user", "Second")
    with client:
        version = client.get("/v1/version").json()
        assert version["api_version"] == 3
        assert "conversation_pinning" in version["features"]
        before = client.get(f"{PATH}/{first.id}").json()["last_message_at"]
        assert client.patch(f"{PATH}/{first.id}", json={"pinned": True}).json()["pinned"]
        rows = client.get(PATH, params={"query": "shared"}).json()
        assert [row["id"] for row in rows] == [first.id, second.id]
        assert rows[0]["pinned"] is True and rows[0]["last_message_at"] == before
        assert (
            client.patch(
                f"{PATH}/{first.id}", json={"pinned": False, "approval_mode": "ask_risky"}
            ).status_code
            == 422
        )
        assert client.get(f"{PATH}/{first.id}").json()["pinned"] is True
        assert client.patch(f"{PATH}/missing", json={"pinned": True}).status_code == 404
        unpin = client.patch(f"{PATH}/{first.id}", json={"pinned": False})
        assert unpin.status_code == 200 and "pinned" not in unpin.json()
        assert [row["id"] for row in client.get(PATH).json()] == [second.id, first.id]
