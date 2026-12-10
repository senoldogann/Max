import unittest

import httpx

from maxd.providers.base import ChatMessage, Done, Error, Provider, TextDelta, ToolCall, Usage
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
    async def test_protocol_events(self) -> None:
        def reply(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=_REPLY)

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider: Provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [event async for event in provider.stream([ChatMessage("user", "weather")])]
        self.assertEqual(
            events,
            [
                TextDelta("hi"),
                ToolCall("call1", "weather", '{"city":"Oulu"}'),
                Usage(12, 3),
                Done(),
            ],
        )

    async def test_provider_body_never_becomes_an_error_message(self) -> None:
        def reply(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text="unexpected secret and private provider detail")

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-test-key"}, None), "test-model", ()
            )
            events = [event async for event in provider.stream([ChatMessage("user", "hi")])]
        self.assertEqual(
            events,
            [Error("entitlement", "The key does not have access to OpenCode Go or this model.")],
        )
