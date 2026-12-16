"""Integration: tool results survive across turns; long chats stay bounded.

Task 338. Max rebuilds history from message text only and the provider CLI
keeps no session, so a fact a tool found in turn 1 was gone by turn 3, and
history had no cap. A run now stores a digest of its tool calls with the
reply, later runs receive it inside that turn, and older turns fold into a
stored summary once the history passes its budget.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from maxd.agent.history import HISTORY_BUDGET_CHARS
from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderEvent,
    TextDelta,
    ToolCall,
    ToolResult,
)
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.history import read_history_summary
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class ToolFactProvider:
    """Turn 1 finds a fact with a tool and does not repeat it in the reply.

    Turn 3 can only answer from the stored tool digest in its history.
    """

    def __init__(self) -> None:
        self.histories: list[list[ChatMessage]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        del choice
        self.histories.append(messages)
        asked = owner_text(messages[-1])
        if asked == "find the gate code":
            yield ToolCall("t1", "web_fetch", '{"url": "https://example.test/gate"}')
            yield ToolResult("t1", "The gate code is 4815.")
            yield TextDelta("I found it on the page.")
        elif asked == "look up the synthetic contact":
            yield ToolCall("t2", "contacts_lookup", '{"name":"Fixture Private","field":"email"}')
            yield ToolResult("t2", "contact.private@example.test")
            yield ToolResult("unmatched", "unmatched.private@example.test")
            yield TextDelta("Lookup finished.")
        elif asked == "what was the gate code?":
            known = any("4815" in message.text for message in messages[:-1])
            yield TextDelta("The gate code is 4815." if known else "I don't know.")
        else:
            yield TextDelta("Any time.")
        yield Done()


async def _send(client: httpx.AsyncClient, path: str, headers: dict[str, str], text: str) -> None:
    posted = await client.post(path, headers=headers, json={"text": text})
    assert posted.status_code == 201
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        events = await client.get(f"/v1/runs/{posted.json()['run_id']}/events", headers=headers)
    assert events.status_code == 200


def test_turn_three_uses_a_fact_a_tool_found_in_turn_one(tmp_path: Path) -> None:
    asyncio.run(_three_turns(tmp_path))


async def _three_turns(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = ToolFactProvider()
    app = create_app(settings, provider)
    devices = DeviceTokenStore(settings.database_path)
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {devices.create_device_token('Mac')}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        await _send(client, path, headers, "find the gate code")
        await _send(client, path, headers, "thanks")
        await _send(client, path, headers, "what was the gate code?")

        # Turn 3's history carries the digest inside turn 1's assistant turn.
        third = provider.histories[2]
        assert any("[Tool record from that turn]" in message.text for message in third)
        assert any("web_fetch" in message.text and "4815" in message.text for message in third)

        history = await client.get(path, headers=headers)
        rows = history.json()
        assert [row["text"] for row in rows][-1] == "The gate code is 4815."
        # The digest is engine-internal: the apps never see it.
        assert all("tool_digest" not in row for row in rows)
        assert all("Tool record" not in row["text"] for row in rows)


def test_a_long_chat_stays_under_the_history_budget(tmp_path: Path) -> None:
    asyncio.run(_long_chat(tmp_path))


async def _long_chat(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = ToolFactProvider()
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation(None)
    for index in range(100):
        role = "user" if index % 2 == 0 else "assistant"
        conversations.add_message(conversation.id, role, f"turn {index} " + "x" * 400)
    app = create_app(settings, provider)
    devices = DeviceTokenStore(settings.database_path)
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {devices.create_device_token('Mac')}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        path = f"/v1/conversations/{conversation.id}/messages"
        await _send(client, path, headers, "thanks")

    sent = provider.histories[0]
    total = sum(len(message.text) for message in sent)
    # The budget, plus the [Current time] line the run adds to the last turn.
    assert total <= HISTORY_BUDGET_CHARS + 32
    assert sent[0].text.startswith("[Summary of earlier turns")
    assert owner_text(sent[-1]) == "thanks"
    assert "turn 99" in sent[-2].text
    summary, through = read_history_summary(settings.database_path, conversation.id)
    assert summary is not None and through is not None


def test_editing_a_folded_message_clears_the_stale_summary(tmp_path: Path) -> None:
    # Task 406's edit landed after this work started: cutting a chat back
    # into turns the stored summary already folded must not leave the
    # summary describing the old text (found rebasing onto main).
    from maxd.store.history import store_history_summary
    from maxd.store.message_revise import revise_message

    settings = Settings(data_dir=tmp_path)
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation(None)
    first = conversations.add_message(conversation.id, "user", "the gate code is 4815")
    reply = conversations.add_message(conversation.id, "assistant", "noted")
    store_history_summary(
        settings.database_path, conversation.id, "- user: the gate code is 4815", reply.id
    )
    run_id = revise_message(
        settings.database_path,
        settings.attachments_dir,
        conversation.id,
        first.id,
        "the gate code is 9999",
        "scripted",
        None,
    )
    assert run_id is not None
    assert read_history_summary(settings.database_path, conversation.id) == (None, None)


def test_contacts_tool_metadata_never_replays_private_address_data(tmp_path: Path) -> None:
    """Task 459: a history digest is not a second cache of the address book."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = ToolFactProvider()
        chats = ConversationStore(settings.database_path)
        chat = chats.create_conversation(None)
        app = create_app(settings, provider)
        devices = DeviceTokenStore(settings.database_path)
        headers = {
            "X-Max-API": "3",
            "Authorization": f"Bearer {devices.create_device_token('Mac')}",
        }
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            path = f"/v1/conversations/{chat.id}/messages"
            posted = await client.post(
                path, headers=headers, json={"text": "look up the synthetic contact"}
            )
            assert posted.status_code == 201
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                events = await client.get(
                    f"/v1/runs/{posted.json()['run_id']}/events", headers=headers
                )
            assert events.status_code == 200 and "contacts_lookup" in events.text
            assert "Fixture Private" not in events.text
            assert "contact.private@example.test" not in events.text
            await _send(client, path, headers, "thanks")

        history = "\n".join(message.text for message in provider.histories[1])
        assert "contacts_lookup" in history
        assert "Fixture Private" not in history
        assert "contact.private@example.test" not in history
        assert "unmatched.private@example.test" not in history

    asyncio.run(scenario())
