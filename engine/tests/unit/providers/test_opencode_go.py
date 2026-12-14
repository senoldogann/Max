import json
import unittest

import httpx

from maxd.attachments.records import PromptAttachment
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import ChatMessage, Done, Error, Provider, TextDelta
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets

_REPLY = (
    'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call1",'
    '"function":{"name":"weather","arguments":"{\\"city\\":"}}]}}]}\n\n'
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
    '"function":{"arguments":"\\"Oulu\\"}"}}]},"finish_reason":"tool_calls"}]}\n\n'
    'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":3}}\n\n'
    "data: [DONE]\n\n"
)


class OpenCodeGoTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_free_wire_refuses_an_unsolicited_tool(self) -> None:
        sent: list[bytes] = []

        def reply(request: httpx.Request) -> httpx.Response:
            sent.append(request.content)
            return httpx.Response(200, text=_REPLY)

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider: Provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", "weather")], "be brief", None, CLI_DEFAULT
                )
            ]
        self.assertEqual(
            events,
            [
                TextDelta("hi"),
                Error("malformed", "OpenCode Go requested a tool on a chat-only run."),
            ],
        )

        payload = json.loads(sent[0])
        self.assertEqual(
            payload["messages"],
            [
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "weather"},
            ],
        )

    async def test_quota_error_carries_the_time_every_window_has_reset(self) -> None:
        def reply(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/v1/usage"):
                return httpx.Response(
                    200,
                    json={
                        "usage": {
                            "rolling": {
                                "status": "rate-limited",
                                "resetsAt": "2026-12-14T00:00:00Z",
                            },
                            "weekly": {
                                "status": "rate-limited",
                                "resetsAt": "2026-12-15T00:00:00Z",
                            },
                        }
                    },
                )
            return httpx.Response(429, text="limited")

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", "hi")], "", None, CLI_DEFAULT
                )
            ]
        self.assertEqual(
            events,
            [
                Error(
                    "quota",
                    "OpenCode Go usage is limited. "
                    "rolling resets at 2026-12-14T00:00:00+00:00, "
                    "weekly resets at 2026-12-15T00:00:00+00:00.",
                    # Still blocked by the weekly window after the rolling one resets.
                    resets_at=1797292800,
                )
            ],
        )

    async def test_quota_error_has_no_reset_time_when_one_window_hides_it(self) -> None:
        def reply(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/v1/usage"):
                usage = {
                    "rolling": {"status": "rate-limited", "resetsAt": "2026-12-14T00:00:00Z"},
                    "weekly": {"status": "rate-limited"},
                }
                return httpx.Response(200, json={"usage": usage})
            return httpx.Response(429, text="limited")

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", "hi")], "", None, CLI_DEFAULT
                )
            ]
        [error] = events
        assert isinstance(error, Error)
        self.assertEqual(error.code, "quota")
        self.assertIsNone(error.resets_at)

    async def test_provider_body_never_becomes_an_error_message(self) -> None:
        def reply(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text="unexpected secret and private provider detail")

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", "hi")], "", None, CLI_DEFAULT
                )
            ]
        self.assertEqual(
            events,
            [Error("entitlement", "The key does not have access to OpenCode Go or this model.")],
        )

    async def test_text_attachment_travels_fenced_in_front_of_its_turn(self) -> None:
        sent: list[bytes] = []

        def reply(request: httpx.Request) -> httpx.Response:
            sent.append(request.content)
            return httpx.Response(
                200,
                text='data: {"choices":[{"delta":{"content":"hi"},'
                '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
            )

        note = PromptAttachment("file-1", "text", "notes.txt", "text/plain", 11, b"hello files")
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", "summarize this", (note,))], "", None, CLI_DEFAULT
                )
            ]
        self.assertEqual(events, [TextDelta("hi"), Done()])
        [message] = json.loads(sent[0])["messages"]
        self.assertIn("<max_attachment", message["content"])
        self.assertIn("hello files", message["content"])
        self.assertTrue(message["content"].endswith("summarize this"))

    async def test_unreadable_attachment_errors_instead_of_being_dropped(self) -> None:
        sent: list[bytes] = []

        def reply(request: httpx.Request) -> httpx.Response:
            sent.append(request.content)
            return httpx.Response(200, text="data: [DONE]\n\n")

        photo = PromptAttachment("file-2", "image", "cat.jpg", "image/jpeg", 3, b"\xff\xd8\xff")
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", "what is this?", (photo,))], "", None, CLI_DEFAULT
                )
            ]
        self.assertEqual(sent, [])
        [error] = events
        assert isinstance(error, Error)
        self.assertEqual(error.code, "unavailable")
        self.assertIn("cat.jpg", error.message)
