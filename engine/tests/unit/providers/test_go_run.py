"""Task 374: only a complete validated public-read batch may continue a Go run."""

import json
from typing import Any, cast
from unittest import IsolatedAsyncioTestCase

import httpx

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import go_run
from maxd.attachments.records import PromptAttachment
from maxd.live.handoff import OwnerControl
from maxd.providers.base import ChatMessage, Done, Error, ProviderPrompt, TextDelta, ToolCall
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets

_URL = "https://example.test/garden"


def reply(delta: dict[str, object], finish: str, *, sentinel: bool = True) -> httpx.Response:
    chunk = json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
    return httpx.Response(200, text=f"data: {chunk}\n\n" + ("data: [DONE]\n\n" if sentinel else ""))


def call(index: int, name: str = "web_fetch", arguments: str | None = None) -> dict[str, object]:
    return {
        "index": index,
        "type": "function",
        "id": f"read-{index}",
        "function": {
            "name": name,
            "arguments": arguments or json.dumps({"url": _URL, "mode": "text"}),
        },
    }


class GoRunTests(IsolatedAsyncioTestCase):
    async def test_complete_round_continues_using_same_run_and_fenced_result(self) -> None:
        events, wire, contexts = await self._run(
            [reply({"tool_calls": [call(0)]}, "tool_calls"), reply({"content": "Iris"}, "stop")]
        )
        self.assertEqual(events, [ToolCall("read-0", "web_fetch"), TextDelta("Iris"), Done()])
        self.assertEqual(
            [tool["function"]["name"] for tool in cast(list[dict[str, Any]], wire[0]["tools"])],
            ["web_fetch"],
        )
        assistant, result = cast(list[dict[str, Any]], wire[1]["messages"])[-2:]
        self.assertEqual(assistant["tool_calls"][0]["id"], "read-0")
        self.assertEqual(
            result,
            {
                "role": "tool",
                "tool_call_id": "read-0",
                "content": "<web_content>Garden: iris</web_content>",
            },
        )
        self.assertEqual([run.run_id for run in contexts], ["test-run"])

    async def test_bad_second_call_does_not_dispatch_first_call(self) -> None:
        for bad in (call(1, "calendar_events"), call(1, arguments='{"mode":"extract"}')):
            with self.subTest(bad=bad):
                events, wire, contexts = await self._run(
                    [reply({"tool_calls": [call(0), bad]}, "tool_calls")]
                )
                self.assertEqual(len(wire), 1)
                self.assertEqual(contexts, [])
                self.assertEqual(len(events), 1)
                self.assertIsInstance(events[0], Error)

    async def test_missing_sentinel_does_not_dispatch(self) -> None:
        events, _, contexts = await self._run(
            [reply({"tool_calls": [call(0)]}, "tool_calls", sentinel=False)]
        )
        self.assertIsInstance(events[-1], Error)
        self.assertEqual(contexts, [])

    async def test_repeated_id_does_not_run_again(self) -> None:
        events, _, contexts = await self._run(
            [
                reply({"tool_calls": [call(0)]}, "tool_calls"),
                reply({"tool_calls": [call(0)]}, "tool_calls"),
            ]
        )
        self.assertIsInstance(events[-1], Error)
        self.assertEqual(len(contexts), 1)

    async def test_round_limit_refuses_last_batch_without_dispatch(self) -> None:
        responses = [
            reply({"tool_calls": [{**call(0), "id": f"round-{step}"}]}, "tool_calls")
            for step in range(5)
        ]
        events, wire, contexts = await self._run(responses)
        self.assertEqual(len(wire), 5)
        self.assertEqual(len(contexts), 4)
        self.assertIsInstance(events[-1], Error)

    async def test_total_call_limit_rejects_the_whole_overflow_batch(self) -> None:
        events, wire, contexts = await self._run(
            [
                reply({"tool_calls": [call(i) for i in range(4)]}, "tool_calls"),
                reply(
                    {"tool_calls": [{**call(i), "id": f"round-two-{i}"} for i in range(5)]},
                    "tool_calls",
                ),
            ]
        )
        self.assertEqual(len(wire), 2)
        self.assertEqual(len(contexts), 4)
        self.assertIsInstance(events[-1], Error)

    async def test_continuation_does_not_retry_after_dispatch(self) -> None:
        events, wire, contexts = await self._run(
            [
                reply({"tool_calls": [call(0)]}, "tool_calls"),
                httpx.Response(503),
            ]
        )
        self.assertEqual(len(wire), 2)
        self.assertEqual(len(contexts), 1)
        self.assertIsInstance(events[-1], Error)

    async def test_unterminated_oversized_sse_line_does_not_dispatch(self) -> None:
        events, wire, contexts = await self._run(
            [
                httpx.Response(200, content=b"data: " + b"a" * (2 * 1024 * 1024)),
            ]
        )
        self.assertEqual(len(wire), 1)
        self.assertEqual(contexts, [])
        self.assertIsInstance(events[-1], Error)

    async def test_text_attachment_travels_fenced_on_the_tool_path(self) -> None:
        note = PromptAttachment("file-1", "text", "notes.txt", "text/plain", 11, b"hello files")
        message = ChatMessage("user", "What grows in the garden?", (note,))
        events, wire, _ = await self._run([reply({"content": "Iris"}, "stop")], message)
        self.assertEqual(events, [TextDelta("Iris"), Done()])
        messages = cast(list[dict[str, Any]], wire[0]["messages"])
        self.assertIn("<max_attachment", messages[-1]["content"])
        self.assertIn("hello files", messages[-1]["content"])

    async def test_unreadable_attachment_errors_on_the_tool_path(self) -> None:
        photo = PromptAttachment("file-2", "image", "cat.jpg", "image/jpeg", 3, b"\xff\xd8\xff")
        message = ChatMessage("user", "What grows in the garden?", (photo,))
        events, wire, contexts = await self._run([], message)
        self.assertEqual(wire, [])
        self.assertEqual(contexts, [])
        [error] = events
        assert isinstance(error, Error)
        self.assertEqual(error.code, "unavailable")
        self.assertIn("cat.jpg", error.message)

    async def _run(
        self,
        responses: list[httpx.Response],
        message: ChatMessage | None = None,
    ) -> tuple[list[object], list[dict[str, object]], list[RunContext]]:
        wire: list[dict[str, object]] = []
        contexts: list[RunContext] = []

        def intercept(request: httpx.Request) -> httpx.Response:
            wire.append(json.loads(request.content))
            return responses.pop(0)

        async def handler(run: RunContext, args: JsonObject) -> ToolResult:
            self.assertEqual(args, {"url": _URL, "mode": "text"})
            contexts.append(run)
            return ToolResult("<web_content>Garden: iris</web_content>", False)

        def validate(args: JsonObject) -> bool:
            return args == {"url": _URL, "mode": "text"}

        registry = ToolRegistry(
            (
                (ToolSpec("web_fetch", "Read public text.", {}, validate), handler),
                (ToolSpec("calendar_events", "Not public.", {}, validate), handler),
            )
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(intercept)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ()
            )
            run = RunContext("test-run", "ask_risky", None, "test-chat", ConversationTaint(False))
            prompt = ProviderPrompt(
                [message or ChatMessage("user", "What grows in the garden?")],
                "Read public text.",
            )
            access = go_run.GoToolAccess()
            tools = go_run.GoTools(access, registry, OwnerControl())
            with access.lease(run):
                events: list[object] = [item async for item in tools.stream(provider, prompt, run)]
        return events, wire, contexts
