"""Task 681: tool narration leaked into the stored shoe-search answer."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta, ToolCall
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.waits import HANG_GUARD_SECONDS


class _Reply:
    def __init__(self, tail: TextDelta) -> None:
        self.tail = tail

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("Looking for size 42. ")
        yield ToolCall("first", "browser_look")
        yield TextDelta("Checking the store. ")
        yield ToolCall("second", "browser_look")
        yield self.tail
        yield Done()


@pytest.mark.parametrize(
    ("tail", "reply"),
    [
        (TextDelta("Size 42 is in stock."), "Size 42 is in stock."),
        (TextDelta("\n\n    Size 42", starts_turn=True), "    Size 42"),
        (TextDelta("\n\n    Size 42"), "\n\n    Size 42"),
        (TextDelta(""), "Looking for size 42. Checking the store. "),
        (TextDelta(" \n "), "Looking for size 42. Checking the store.  \n "),
    ],
)
def test_chat_commits_only_the_final_text_when_present(
    tmp_path: Path, tail: TextDelta, reply: str
) -> None:
    """A shoe search with two tool rounds stores the answer, not its narration."""
    asyncio.run(_assert_committed_reply(tmp_path, tail, reply))


async def _assert_committed_reply(tmp_path: Path, tail: TextDelta, reply: str) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, _Reply(tail))
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        created = await client.post("/v1/conversations", headers=headers, json={})
        assert created.status_code == 201
        path = f"/v1/conversations/{created.json()['id']}/messages"
        posted = await client.post(path, headers=headers, json={"text": "Find shoes."})
        assert posted.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            events = await client.get(f"/v1/runs/{posted.json()['run_id']}/events", headers=headers)
        assert events.status_code == 200 and "event: done" in events.text
        assert events.text.count("event: tool_call") == 2
        history = await client.get(path, headers=headers)
        assert [row["text"] for row in history.json()] == ["Find shoes.", reply]
