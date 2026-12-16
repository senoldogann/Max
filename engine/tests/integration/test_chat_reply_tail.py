"""Task 681: tool narration leaked into the stored shoe-search answer."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderEvent,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.providers.claude_cli.parse import ReplyStream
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


class _RetriedReply:
    """Real CLI lines through the real parser: a retried partial, then a shorter answer."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        parser = ReplyStream()
        for line in _RETRY_LINES:
            for event in parser.parse(json.dumps(line)):
                yield event


def _start(message_id: str) -> dict[str, object]:
    return {
        "type": "stream_event",
        "event": {"type": "message_start", "message": {"id": message_id}},
    }


def _delta(text: str) -> dict[str, object]:
    delta = {
        "type": "content_block_delta",
        "index": 0,
        "delta": {"type": "text_delta", "text": text},
    }
    return {"type": "stream_event", "event": delta}


_RETRY_LINES: list[dict[str, object]] = [
    _start("retry-1"),
    _delta("Count: 120"),
    _start("retry-2"),
    _delta("Count: 12"),
    {"type": "result", "subtype": "success", "is_error": False, "result": "Count: 12"},
]


def test_chat_commits_the_final_answer_not_the_longer_retried_partial(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 783): the stored reply kept "Count: 120"."""
    events = asyncio.run(
        _assert_committed_reply(tmp_path, _RetriedReply(), "Count: 12", tool_calls=0)
    )
    fixture = (
        Path(__file__).resolve().parents[3]
        / "apps/MaxKit/Tests/MaxKitTests/Fixtures/text-delta-turn-start.json"
    )
    payloads = [json.loads(line[6:]) for line in events.splitlines() if line.startswith("data: ")]
    assert [payload for payload in payloads if payload["type"] == "text_delta"] == [
        {"type": "text_delta", "text": "Count: 120"},
        json.loads(fixture.read_text()),
    ]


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
    asyncio.run(_assert_committed_reply(tmp_path, _Reply(tail), reply, tool_calls=2))


async def _assert_committed_reply(
    tmp_path: Path, provider: _Reply | _RetriedReply, reply: str, tool_calls: int
) -> str:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, provider)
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
        assert events.text.count("event: tool_call") == tool_calls
        history = await client.get(path, headers=headers)
        assert [row["text"] for row in history.json()] == ["Find shoes.", reply]
        return events.text
