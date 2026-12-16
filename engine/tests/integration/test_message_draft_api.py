"""Message draft card Send over HTTP (task 866)."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api import message_drafts as api_message_drafts
from maxd.messages.logic import Recipient
from maxd.messages.sender import SendError
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, initialize_database
from maxd.store.message_drafts import MessageDraft, MessageDraftStore
from maxd.store.policy import CategoryId, PolicyStore


class _Sender:
    def __init__(self, error: str | None = None) -> None:
        self.sent: list[tuple[Recipient, str]] = []
        self.error = error

    async def send(self, recipient: Recipient, text: str) -> None:
        if self.error is not None:
            raise SendError(self.error)
        self.sent.append((recipient, text))


def _api(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, sender: _Sender | None = None
) -> tuple[httpx.Client, dict[str, str], _Sender, Settings]:
    settings = Settings(data_dir=tmp_path)
    fake = sender or _Sender()
    monkeypatch.setattr(api_message_drafts, "AppleScriptSender", lambda: fake)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    client = cast(httpx.Client, TestClient(create_app(settings, None)))
    return client, {"X-Max-API": "3", "Authorization": f"Bearer {token}"}, fake, settings


def _seed(settings: Settings) -> tuple[MessageDraftStore, MessageDraft]:
    database = settings.database_path
    initialize_database(database)
    chat = ConversationStore(database).create_conversation("messages")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            ("draft-run", chat.id, "running", "2026-12-16T00:00:00+00:00"),
        )
    store = MessageDraftStore(database)
    return store, store.create(chat.id, "draft-run", "+15551234567", "On my way")


def _saved(store: MessageDraftStore, draft_id: str) -> MessageDraft:
    draft = store.get(draft_id)
    assert draft is not None
    return draft


def test_send_tap_is_approval_and_uses_messages_send_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    response = client.post(f"/v1/message-drafts/{draft.id}/send", headers=headers)
    assert response.status_code == 200
    assert response.json() == {
        "id": draft.id,
        "to": "+15551234567",
        "text": "On my way",
        "status": "sent",
    }
    assert sender.sent == [(Recipient("handle", "+15551234567"), "On my way")]
    assert _saved(store, draft.id).status == "sent"
    again = client.post(f"/v1/message-drafts/{draft.id}/send", headers=headers)
    assert again.status_code == 409 and len(sender.sent) == 1
    assert client.post("/v1/message-drafts/missing/send", headers=headers).status_code == 404


@pytest.mark.parametrize("category", ["send", "desktop_control"])
def test_a_policy_block_still_refuses_the_send_tap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, category: CategoryId
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    policy = PolicyStore(settings.database_path)
    policy.patch(category, "block", policy.read().revision)
    response = client.post(f"/v1/message-drafts/{draft.id}/send", headers=headers)
    assert response.status_code == 409
    assert f"Blocked by permissions: {category}" in response.json()["detail"]
    assert sender.sent == [] and _saved(store, draft.id).status == "pending"


def test_a_failed_send_leaves_the_draft_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sender = _Sender("Messages did not send the message.")
    client, headers, sender, settings = _api(monkeypatch, tmp_path, sender)
    store, draft = _seed(settings)
    response = client.post(f"/v1/message-drafts/{draft.id}/send", headers=headers)
    assert response.status_code == 409 and "did not send" in response.json()["detail"]
    assert _saved(store, draft.id).status == "pending"


def test_edit_updates_pending_text_and_send_uses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    url = f"/v1/message-drafts/{draft.id}"
    response = client.put(url, headers=headers, json={"text": "See you at six"})
    assert response.status_code == 200
    assert response.json() == {
        "id": draft.id,
        "to": "+15551234567",
        "text": "See you at six",
        "status": "pending",
    }
    assert client.put(url, headers=headers, json={"text": "bad\x00"}).status_code == 422
    assert client.put(url, headers=headers, json={"text": "x", "extra": 1}).status_code == 422
    assert _saved(store, draft.id).text == "See you at six"
    sent = client.post(f"{url}/send", headers=headers)
    assert sent.status_code == 200
    assert sender.sent == [(Recipient("handle", "+15551234567"), "See you at six")]


def test_discard_closes_without_sending_and_closed_actions_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    url = f"/v1/message-drafts/{draft.id}"
    response = client.delete(url, headers=headers)
    assert response.status_code == 200 and response.json()["status"] == "discarded"
    assert sender.sent == [] and _saved(store, draft.id).status == "discarded"
    assert client.post(f"{url}/send", headers=headers).status_code == 409
    assert client.put(url, headers=headers, json={"text": "late"}).status_code == 409
    assert client.delete(url, headers=headers).status_code == 409
    assert client.delete("/v1/message-drafts/missing", headers=headers).status_code == 404


def test_message_draft_routes_need_auth_and_list_feature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    _, draft = _seed(settings)
    assert "message_drafts" in client.get("/v1/version", headers=headers).json()["features"]
    assert client.post(f"/v1/message-drafts/{draft.id}/send").status_code == 401
    assert client.put(f"/v1/message-drafts/{draft.id}", json={"text": "x"}).status_code == 401
    assert client.delete(f"/v1/message-drafts/{draft.id}").status_code == 401
    assert sender.sent == []
