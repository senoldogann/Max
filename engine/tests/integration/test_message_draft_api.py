"""Message draft card Send over HTTP (task 866)."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from maxd.api import create_app
from maxd.api import message_drafts as api_message_drafts
from maxd.messages.logic import Recipient
from maxd.messages.sender import SendError
from maxd.providers.base import Done
from maxd.rich_items import encode_items, message_draft_item
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message, finish_chat_message
from maxd.store.conversation_delete import delete_conversation
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.message_drafts import MessageDraft, MessageDraftStore
from maxd.store.message_revise import ChatBusy, revise_message
from maxd.store.policy import CategoryId, PolicyStore
from maxd.store.run_resume import claim_manual_resume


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


def _seed(
    settings: Settings, *, resume: bool = False, text: str = "On my way"
) -> tuple[MessageDraftStore, MessageDraft]:
    database = settings.database_path
    chat = ConversationStore(database).create_conversation("messages")
    assert accept_chat_message(database, chat.id, "draft it", "fake", "owner")
    run = claim_next_chat_message(database, chat.id)
    assert run
    if resume:
        assert RunStore(database).try_interrupt_run(run.id, "interrupted")
        assert claim_manual_resume(database, run.id, "Continue", "fake")
        run = claim_next_chat_message(database, chat.id)
        assert run
    store = MessageDraftStore(database)
    draft = store.create(chat.id, run.id, "+15551234567", text)
    items = encode_items([message_draft_item(draft.id, draft.recipient, draft.text)])
    assert finish_chat_message(database, run, Done(), "drafted", items, 1)
    return store, draft


def _saved(store: MessageDraftStore, draft_id: str) -> MessageDraft:
    draft = store.get(draft_id)
    assert draft is not None
    return draft


def _revision(client: httpx.Client, headers: dict[str, str], draft_id: str) -> str:
    response = client.get(f"/v1/message-drafts/{draft_id}", headers=headers)
    assert response.status_code == 200
    return str(response.json()["revision"])


def test_send_tap_is_approval_and_uses_messages_send_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    response = client.post(
        f"/v1/message-drafts/{draft.id}/send",
        headers=headers,
        json={"revision": _revision(client, headers, draft.id)},
    )
    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("id", "to", "text", "status")} == {
        "id": draft.id,
        "to": "+15551234567",
        "text": "On my way",
        "status": "sent",
    }
    assert len(body["revision"]) == 64
    assert sender.sent == [(Recipient("handle", "+15551234567"), "On my way")]
    assert _saved(store, draft.id).status == "sent"
    again = client.post(
        f"/v1/message-drafts/{draft.id}/send",
        headers=headers,
        json={"revision": _revision(client, headers, draft.id)},
    )
    assert again.status_code == 409 and len(sender.sent) == 1
    missing = client.post(
        "/v1/message-drafts/missing/send", headers=headers, json={"revision": "0" * 64}
    )
    assert missing.status_code == 404


@pytest.mark.parametrize("category", ["send", "desktop_control"])
def test_a_policy_block_still_refuses_the_send_tap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, category: CategoryId
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    policy = PolicyStore(settings.database_path)
    policy.patch(category, "block", policy.read().revision)
    response = client.post(
        f"/v1/message-drafts/{draft.id}/send",
        headers=headers,
        json={"revision": _revision(client, headers, draft.id)},
    )
    assert response.status_code == 409
    assert f"Blocked by permissions: {category}" in response.json()["detail"]
    assert sender.sent == [] and _saved(store, draft.id).status == "pending"


def test_a_failed_send_leaves_the_draft_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sender = _Sender("Messages did not send the message.")
    client, headers, sender, settings = _api(monkeypatch, tmp_path, sender)
    store, draft = _seed(settings)
    response = client.post(
        f"/v1/message-drafts/{draft.id}/send",
        headers=headers,
        json={"revision": _revision(client, headers, draft.id)},
    )
    assert response.status_code == 409 and "did not send" in response.json()["detail"]
    assert _saved(store, draft.id).status == "pending"
    sender.error = None
    retry = client.post(
        f"/v1/message-drafts/{draft.id}/send",
        headers=headers,
        json={"revision": _revision(client, headers, draft.id)},
    )
    assert retry.status_code == 200
    assert len(sender.sent) == 1


def test_edit_updates_pending_text_and_send_uses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    url = f"/v1/message-drafts/{draft.id}"
    response = client.put(url, headers=headers, json={"text": "See you at six"})
    assert response.status_code == 200
    body = response.json()
    assert {key: body[key] for key in ("id", "to", "text", "status")} == {
        "id": draft.id,
        "to": "+15551234567",
        "text": "See you at six",
        "status": "pending",
    }
    assert body["revision"] == _revision(client, headers, draft.id)
    assert client.put(url, headers=headers, json={"text": "bad\x00"}).status_code == 422
    assert client.put(url, headers=headers, json={"text": "x", "extra": 1}).status_code == 422
    assert _saved(store, draft.id).text == "See you at six"
    sent = client.post(f"{url}/send", headers=headers, json={"revision": body["revision"]})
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
    closed = client.post(
        f"{url}/send", headers=headers, json={"revision": _revision(client, headers, draft.id)}
    )
    assert closed.status_code == 409
    assert client.put(url, headers=headers, json={"text": "late"}).status_code == 409
    assert client.delete(url, headers=headers).status_code == 409
    assert client.delete("/v1/message-drafts/missing", headers=headers).status_code == 404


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
    assert client.get(f"/v1/message-drafts/{draft.id}").status_code == 401
    assert client.post(f"/v1/message-drafts/{draft.id}/send").status_code == 401
    assert client.put(f"/v1/message-drafts/{draft.id}", json={"text": "x"}).status_code == 401
    assert client.delete(f"/v1/message-drafts/{draft.id}").status_code == 401
    assert sender.sent == []


@pytest.mark.parametrize("stale", ["revised", "cut", "orphan"])
def test_stale_actions_preserve_draft(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stale: str
) -> None:
    """Task 912, #1060 review: an old pending row is not a retained owner turn."""
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings, resume=True)
    with closing(sqlite3.connect(store.database_path)) as db, db:
        if stale == "revised":
            db.execute("UPDATE messages SET run_id = ? WHERE role = 'user'", (draft.run_id,))
        elif stale == "cut":
            db.execute("DELETE FROM messages WHERE role = 'user'")
        else:
            db.execute("UPDATE messages SET items_json = '[]' WHERE role = 'assistant'")
    url = f"/v1/message-drafts/{draft.id}"
    revision = _revision(client, headers, draft.id)
    for response in (
        client.put(url, headers=headers, json={"text": "later"}),
        client.post(url + "/send", headers=headers, json={"revision": revision}),
        client.delete(url, headers=headers),
    ):
        assert response.status_code == 409 and response.json()["detail"]["code"] == "draft_stale"
    assert store.get(draft.id) == draft and not sender.sent


def test_claim_excludes_concurrent_send_and_cut(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 912, #1060 review: two app instances, no shared route lock or real dispatch."""
    other, headers, duplicate, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings, resume=True)
    url = f"/v1/message-drafts/{draft.id}/send"
    revision = _revision(other, headers, draft.id)

    def revise() -> None:
        assert revise_message(
            store.database_path, tmp_path, draft.conversation_id, "owner", "edited", "fake", None
        )

    class InFlight(_Sender):
        async def send(self, recipient: Recipient, text: str) -> None:
            response = await asyncio.to_thread(
                other.post, url, headers=headers, json={"revision": revision}
            )
            assert response.status_code == 409 and not duplicate.sent
            assert _saved(store, draft.id).status == "sending"
            with pytest.raises(ChatBusy):
                revise()
            deleted = delete_conversation(store.database_path, tmp_path, draft.conversation_id)
            assert deleted == "active"
            await super().send(recipient, text)

    client, headers, sender, _ = _api(monkeypatch, tmp_path, InFlight())
    assert client.post(url, headers=headers, json={"revision": revision}).status_code == 200
    assert len(sender.sent) == 1
    revise()
    assert _saved(store, draft.id).status == "sent"


def test_uncertain_send_does_not_retry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Task 912, #1060 review: Messages may have accepted a timed-out delivery."""

    class Timeout(_Sender):
        async def send(self, recipient: Recipient, text: str) -> None:
            await super().send(recipient, text)
            raise TimeoutError

    client, headers, sender, settings = _api(monkeypatch, tmp_path, Timeout())
    store, draft = _seed(settings)
    url = f"/v1/message-drafts/{draft.id}/send"
    revision = _revision(client, headers, draft.id)
    for _ in range(2):
        result = client.post(url, headers=headers, json={"revision": revision})
        assert result.status_code == 409
        assert result.json()["detail"]["code"] == "draft_delivery_unknown"
    assert len(sender.sent) == 1 and _saved(store, draft.id).status == "delivery_unknown"


def test_restart_retires_send_without_retry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 912: a committed claim after a crash cannot safely return to pending."""
    client, headers, _sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    revision = _revision(client, headers, draft.id)
    assert store.admit(draft.id, "sending", None, "lost", revision=revision)
    client, headers, sender, _ = _api(monkeypatch, tmp_path)
    assert not store.settle(draft.id, "lost", "sent")
    blocked = client.post(
        f"/v1/message-drafts/{draft.id}/send", headers=headers, json={"revision": revision}
    )
    assert blocked.status_code == 409
    assert not sender.sent and _saved(store, draft.id).status == "delivery_unknown"


def test_get_draft_returns_current_full_text_and_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 924: the card loads full text and recipient before Edit/Send."""
    long_text = "a" * 2000
    client, headers, _sender, settings = _api(monkeypatch, tmp_path)
    _store, draft = _seed(settings, text=long_text)
    url = f"/v1/message-drafts/{draft.id}"
    response = client.get(url, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert (body["id"], body["to"], body["text"], body["status"]) == (
        draft.id,
        draft.recipient,
        long_text,
        "pending",
    )
    assert len(body["revision"]) == 64
    assert client.get("/v1/message-drafts/missing", headers=headers).status_code == 404
    assert client.get(url).status_code == 401


def test_a_draft_longer_than_the_preview_is_refused_without_its_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 924: Send cannot dispatch the unseen 2,000-character tail."""
    long_text = "a" * 2000
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings, text=long_text)
    url = f"/v1/message-drafts/{draft.id}"

    missing = client.post(f"{url}/send", headers=headers)
    assert missing.status_code == 422
    wrong = client.post(f"{url}/send", headers=headers, json={"revision": "0" * 64})
    assert wrong.status_code == 409
    assert wrong.json()["detail"]["code"] == "draft_changed"
    assert sender.sent == [] and _saved(store, draft.id).status == "pending"

    snapshot = client.get(url, headers=headers)
    assert snapshot.status_code == 200
    sent = client.post(
        f"{url}/send", headers=headers, json={"revision": snapshot.json()["revision"]}
    )
    assert sent.status_code == 200
    assert sender.sent == [(Recipient("handle", "+15551234567"), long_text)]


def test_send_after_server_edit_is_refused_until_the_card_reloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 924: a PUT after the card was shown invalidates its revision."""
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    url = f"/v1/message-drafts/{draft.id}"
    shown = client.get(url, headers=headers)
    assert shown.status_code == 200
    old_revision = shown.json()["revision"]

    edited = client.put(url, headers=headers, json={"text": "See you at six"})
    assert edited.status_code == 200
    refused = client.post(f"{url}/send", headers=headers, json={"revision": old_revision})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "draft_changed"
    assert sender.sent == [] and _saved(store, draft.id).status == "pending"

    fresh = client.get(url, headers=headers).json()
    assert fresh["text"] == "See you at six" and fresh["revision"] != old_revision
    sent = client.post(f"{url}/send", headers=headers, json={"revision": fresh["revision"]})
    assert sent.status_code == 200
    assert sender.sent == [(Recipient("handle", "+15551234567"), "See you at six")]


def test_a_tainted_draft_sends_only_with_its_revision_and_gate_sees_taint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 924: Send passes the stored conversation taint to the gate."""
    real_gate = api_message_drafts._CardApprovedGate  # pyright: ignore[reportPrivateUsage]
    seen: list[bool] = []

    class RecordingGate(real_gate):
        async def check(self, run, tool, target):  # pyright: ignore[reportUnknownParameterType, reportMissingParameterType]
            seen.append(run.taint.is_set())
            return await super().check(run, tool, target)

    monkeypatch.setattr(api_message_drafts, "_CardApprovedGate", RecordingGate)
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    ConversationTaintStore(settings.database_path).mark_run(draft.run_id)
    url = f"/v1/message-drafts/{draft.id}"

    wrong = client.post(f"{url}/send", headers=headers, json={"revision": "0" * 64})
    assert wrong.status_code == 409 and not sender.sent
    snapshot = client.get(url, headers=headers)
    assert snapshot.status_code == 200
    sent = client.post(
        f"{url}/send", headers=headers, json={"revision": snapshot.json()["revision"]}
    )
    assert sent.status_code == 200
    assert sender.sent == [(Recipient("handle", "+15551234567"), "On my way")]
    assert _saved(store, draft.id).status == "sent"
    assert seen == [True]


@pytest.mark.parametrize("category", ["send", "desktop_control"])
def test_a_tainted_draft_with_a_block_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, category: CategoryId
) -> None:
    """Task 924: a block on any send category still refuses a tainted draft."""
    client, headers, sender, settings = _api(monkeypatch, tmp_path)
    store, draft = _seed(settings)
    ConversationTaintStore(settings.database_path).mark_run(draft.run_id)
    policy = PolicyStore(settings.database_path)
    policy.patch(category, "block", policy.read().revision)
    url = f"/v1/message-drafts/{draft.id}"
    snapshot = client.get(url, headers=headers)
    assert snapshot.status_code == 200
    response = client.post(
        f"{url}/send", headers=headers, json={"revision": snapshot.json()["revision"]}
    )
    assert response.status_code == 409
    assert f"Blocked by permissions: {category}" in response.json()["detail"]
    assert sender.sent == [] and _saved(store, draft.id).status == "pending"


def test_draft_revision_wire_versions_both_ways() -> None:
    """Task 924: old responses lack revision and old readers ignore it."""

    class OldOut(BaseModel):
        id: str
        to: str
        text: str
        status: str

    old = {"id": "d1", "to": "+15551234567", "text": "On my way", "status": "pending"}
    new = {**old, "revision": "a" * 64}
    assert api_message_drafts.MessageDraftOut.model_validate(old).revision == ""
    assert OldOut.model_validate(new).model_dump() == old
    body = api_message_drafts.MessageDraftSendBody
    assert body.model_validate({"revision": "a" * 64}).revision == "a" * 64
    for bad in ({}, {"revision": "a" * 64, "extra": 1}):
        with pytest.raises(ValidationError):
            body.model_validate(bad)
