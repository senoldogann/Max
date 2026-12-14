"""Editing a sent message and asking for another answer.

Both routes cut the chat at one turn and answer it again, so the tests check
the provider's history (what the cut leaves the next run to see), the stored
messages, and the two refusals: a chat with a reply in flight and a message
that is not a turn the route can cut.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import httpx

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class NumberedReply:
    """Answers every turn with "reply to <text>", counting the calls."""

    def __init__(self) -> None:
        self.histories: list[list[str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        yield TextDelta(f"reply {len(self.histories)} to {owner_text(messages[-1])}")
        yield Done()


class HeldFirstReply(NumberedReply):
    """Holds the first run until the test releases it."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.histories.append([owner_text(item) for item in messages])
        if len(self.histories) == 1:
            self.started.set()
            await self.release.wait()
        yield TextDelta(f"reply {len(self.histories)} to {owner_text(messages[-1])}")
        yield Done()


def _headers(settings: Settings) -> dict[str, str]:
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}


async def _open_chat(
    client: httpx.AsyncClient, headers: dict[str, str], provider: NumberedReply
) -> tuple[str, list[dict[str, str]]]:
    """One finished exchange: "first" and its reply, run to completion."""
    created = await client.post("/v1/conversations", headers=headers, json={})
    assert created.status_code == 201
    path = f"/v1/conversations/{created.json()['id']}/messages"
    first = await client.post(path, headers=headers, json={"text": "first"})
    assert first.status_code == 201
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await client.get(f"/v1/runs/{first.json()['run_id']}/events", headers=headers)
    stored = (await client.get(path, headers=headers)).json()
    assert [item["text"] for item in stored] == ["first", "reply 1 to first"]
    return created.json()["id"], stored


def test_editing_a_message_cuts_its_reply_and_answers_the_new_text(tmp_path: Path) -> None:
    asyncio.run(_editing_a_message_cuts_its_reply_and_answers_the_new_text(tmp_path))


async def _editing_a_message_cuts_its_reply_and_answers_the_new_text(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        edited = await client.post(
            f"{path}/{stored[0]['id']}/edit", headers=headers, json={"text": "second"}
        )
        assert edited.status_code == 201
        assert edited.json()["run_state"] == "running"
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{edited.json()['run_id']}/events", headers=headers)

        # The cut turn is all the provider saw, and the old reply is gone.
        assert provider.histories[-1] == ["second"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["second", "reply 2 to second"]
        assert history[0]["run_id"] == edited.json()["run_id"]

        # The cut run keeps its record in Activity: the reply left the chat,
        # the run that produced it stays.
        runs = RunStore(settings.database_path).list_runs(conversation_id)
        assert [run.status for run in runs] == ["done", "done"]


def test_asking_again_on_the_reply_answers_the_same_turn_once_more(tmp_path: Path) -> None:
    asyncio.run(_asking_again_on_the_reply_answers_the_same_turn_once_more(tmp_path))


async def _asking_again_on_the_reply_answers_the_same_turn_once_more(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        again = await client.post(f"{path}/{stored[1]['id']}/regenerate", headers=headers)
        assert again.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)

        assert provider.histories[-1] == ["first"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 2 to first"]
        # The owner's message is the one the new run answers.
        assert history[0]["run_id"] == again.json()["run_id"]
        assert history[0]["created_at"] == stored[0]["created_at"]


def test_asking_again_on_a_failed_turn_keeps_the_owner_message(tmp_path: Path) -> None:
    asyncio.run(_asking_again_on_a_failed_turn_keeps_the_owner_message(tmp_path))


async def _asking_again_on_a_failed_turn_keeps_the_owner_message(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    held = HeldFirstReply()
    app = create_app(settings, held)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, headers=headers, json={"text": "first"})
        await asyncio.wait_for(held.started.wait(), HANG_GUARD_SECONDS)
        owner = (await client.get(path, headers=headers)).json()[0]["id"]
        busy = await client.post(f"{path}/{owner}/regenerate", headers=headers)
        assert busy.status_code == 409
        assert "Stop it first" in busy.json()["detail"]

        held.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{first.json()['run_id']}/events", headers=headers)
        stored = (await client.get(path, headers=headers)).json()
        again = await client.post(f"{path}/{stored[0]['id']}/regenerate", headers=headers)
        assert again.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await client.get(f"/v1/runs/{again.json()['run_id']}/events", headers=headers)
        assert held.histories[-1] == ["first"]
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 2 to first"]


def test_a_reply_cannot_be_edited_and_an_unknown_message_is_404(tmp_path: Path) -> None:
    asyncio.run(_a_reply_cannot_be_edited_and_an_unknown_message_is_404(tmp_path))


async def _a_reply_cannot_be_edited_and_an_unknown_message_is_404(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = NumberedReply()
    app = create_app(settings, provider)
    headers = _headers(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        conversation_id, stored = await _open_chat(client, headers, provider)
        path = f"/v1/conversations/{conversation_id}/messages"
        reply_edit = await client.post(
            f"{path}/{stored[1]['id']}/edit", headers=headers, json={"text": "changed"}
        )
        assert reply_edit.status_code == 422
        assert "your own message" in reply_edit.json()["detail"]
        missing = str(uuid4())
        for route in ("edit", "regenerate"):
            unknown = await client.post(
                f"{path}/{missing}/{route}",
                headers=headers,
                json={"text": "changed"} if route == "edit" else {},
            )
            assert unknown.status_code == 404
        other = await client.post("/v1/conversations", headers=headers, json={})
        elsewhere = await client.post(
            f"/v1/conversations/{other.json()['id']}/messages/{stored[0]['id']}/regenerate",
            headers=headers,
        )
        assert elsewhere.status_code == 404
        # Nothing was cut: the exchange is still whole.
        history = (await client.get(path, headers=headers)).json()
        assert [item["text"] for item in history] == ["first", "reply 1 to first"]
