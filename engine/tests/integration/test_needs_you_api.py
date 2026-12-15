"""The needs-you list over the engine API (task 334).

One list joins the pending approvals, the unanswered questions and the runs
that wait for a provider window, oldest first, and counts them for the badge.
"""

import asyncio
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.json_types import JsonObject
from maxd.providers.base import Error
from maxd.rich_items import ITEMS_SCHEMA, QuestionOption, encode_items, question_item
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.db import connect
from support.approval_fixture import approval_fixture, start_run
from support.waits import HANG_GUARD_SECONDS


def _items(body: JsonObject) -> list[JsonObject]:
    items = body["items"]
    assert isinstance(items, list)
    return [cast(JsonObject, item) for item in items]


async def _listed(client: httpx.AsyncClient) -> JsonObject:
    """The list, once a row has landed: the gate opens its card off the loop."""
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            body = cast(JsonObject, (await client.get("/v1/needs-you")).json())
            if body["count"]:
                return body
            await asyncio.sleep(0.01)


def _ask_a_question(database_path: Path, question: str) -> str:
    """A chat whose newest reply asks the owner a question; the message id."""
    conversations = ConversationStore(database_path)
    conversation = conversations.create_conversation("Pick a plan")
    assert RunStore(database_path).create_run(conversation.id).id
    item = question_item(
        "call_1",
        question,
        [QuestionOption(id="1", label="Weekly"), QuestionOption(id="2", label="Monthly")],
    )
    message = conversations.add_message(
        conversation.id,
        "assistant",
        f"{question} 1) Weekly 2) Monthly",
        items_json=encode_items([item]),
        items_schema=ITEMS_SCHEMA,
    )
    return message.id


def test_the_list_needs_the_device_token_and_is_empty_in_a_new_store(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture phone")
    auth = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    anonymous = cast(httpx.Client, TestClient(app))
    client = cast(httpx.Client, TestClient(app))
    assert anonymous.get("/v1/needs-you").status_code == 401
    assert (
        anonymous.get(
            "/v1/needs-you", headers={"X-Max-API": "3", "Authorization": "Bearer nope"}
        ).status_code
        == 401
    )
    answer = client.get("/v1/needs-you", headers=auth)
    assert answer.status_code == 200
    assert answer.json() == {"count": 0, "items": []}


def test_a_waiting_approval_is_listed_until_the_owner_decides(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, fake, _, _, _):
            await start_run(client, "ask_risky")
            await fake.started.wait()
            body = await _listed(client)
            items = _items(body)
            assert body["count"] == 1
            assert [item["kind"] for item in items] == ["approval"]
            # The row shows the card's own summary, cut if it is long.
            assert str(items[0]["title"]).startswith("Send: ")
            assert "Send reply" in str(items[0]["title"])
            assert items[0]["run_id"] and items[0]["conversation_id"]
            assert items[0]["since"]
            denied = await client.post(
                f"/v1/approvals/{items[0]['id']}/decision", json={"allow": False}
            )
            assert denied.is_success, denied.text
            assert (await client.get("/v1/needs-you")).json() == {"count": 0, "items": []}

    asyncio.run(scenario())


def test_a_question_is_listed_until_the_owner_speaks(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, _, store, _, _):
            _ask_a_question(store.database_path, "How often should it run?")
            body = (await client.get("/v1/needs-you")).json()
            items = _items(body)
            assert body["count"] == 1
            assert (items[0]["kind"], items[0]["title"]) == (
                "question",
                "How often should it run?",
            )
            ConversationStore(store.database_path).add_message(
                str(items[0]["conversation_id"]), "user", "Weekly, please"
            )
            assert (await client.get("/v1/needs-you")).json() == {"count": 0, "items": []}

    asyncio.run(scenario())


def test_a_run_that_hit_the_usage_window_is_listed(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, _, store, _, _):
            conversations = ConversationStore(store.database_path)
            conversation = conversations.create_conversation("Summarize the inbox")
            runs = RunStore(store.database_path)
            run = runs.create_run(conversation.id)
            assert runs.try_end_run(
                run.id, Error(code="quota", message="The usage window is used up.")
            )
            body = (await client.get("/v1/needs-you")).json()
            items = _items(body)
            assert body["count"] == 1
            assert (items[0]["kind"], items[0]["title"]) == (
                "blocked",
                "The usage window is used up.",
            )
            conversations.add_message(conversation.id, "user", "Try again now")
            assert (await client.get("/v1/needs-you")).json() == {"count": 0, "items": []}

    asyncio.run(scenario())


def test_the_list_is_oldest_first(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with approval_fixture(tmp_path, 3) as (client, _, store, _, _):
            database_path = store.database_path
            message_id = _ask_a_question(database_path, "How often should it run?")
            conversation = ConversationStore(database_path).create_conversation(
                "Summarize the inbox"
            )
            runs = RunStore(database_path)
            run = runs.create_run(conversation.id)
            assert runs.try_end_run(run.id, Error(code="reset", message="Come back later."))
            # Fixed times, so the order is the contract and not the wall clock.
            with closing(connect(database_path)) as db, db:
                db.execute(
                    "UPDATE messages SET created_at=? WHERE id=?",
                    ("2026-01-01T10:00:02+00:00", message_id),
                )
                db.execute(
                    "UPDATE runs SET created_at=? WHERE id=?",
                    ("2026-01-01T10:00:01+00:00", run.id),
                )
            body = (await client.get("/v1/needs-you")).json()
            items = _items(body)
            assert body["count"] == 2
            assert [item["kind"] for item in items] == ["blocked", "question"]
            assert [str(item["since"]) for item in items] == [
                "2026-01-01T10:00:01+00:00",
                "2026-01-01T10:00:02+00:00",
            ]

    asyncio.run(scenario())
