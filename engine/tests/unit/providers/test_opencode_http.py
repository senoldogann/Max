import json
import unittest
from collections.abc import AsyncIterator

import httpx

from maxd.json_logging import JsonFormatter
from maxd.providers._opencode_http import COMPLETIONS_URL, USAGE_URL, GoFailure, stream_go
from maxd.providers._opencode_stream import GoDone, GoText
from maxd.providers.secrets import Secrets

_FINISH = 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'


class _DisconnectAfterText(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b'data: {"choices":[{"delta":{"content":"hi"},"finish_reason":null}]}\n\n'
        raise httpx.ReadError("fake disconnect")


class OpenCodeTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_sets_streaming_includes_usage_and_sends_tools(self) -> None:
        def reply(request: httpx.Request) -> httpx.Response:
            self.assertEqual(str(request.url), COMPLETIONS_URL)
            self.assertEqual(request.headers["Authorization"], "Bearer fake-test-key")
            self.assertEqual(
                json.loads(request.content),
                {
                    "messages": [],
                    "tools": [{"type": "function"}],
                    "stream": True,
                    "stream_options": {"include_usage": True},
                },
            )
            return httpx.Response(200, text=_FINISH)

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            payload: dict[str, object] = {"messages": [], "tools": [{"type": "function"}]}
            result = [event async for event in stream_go(client, "fake-test-key", payload)]
        self.assertEqual(result, [GoDone("stop", None)])

    async def test_auth_and_entitlement_do_not_retry(self) -> None:
        await self._checks_error(401, "auth")
        await self._checks_error(403, "entitlement")

    async def _checks_error(self, status: int, expected: str) -> None:
        calls = 0

        def reply(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(status, text="fake-test-key")

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            with self.assertRaises(GoFailure) as error:
                await anext(stream_go(client, "fake-test-key", {}))
        self.assertEqual(error.exception.kind, expected)
        self.assertNotIn("fake-test-key", str(error.exception))
        self.assertEqual(calls, 1)

    async def test_quota_queries_usage_without_replaying_the_post(self) -> None:
        paths: list[str] = []

        def reply(request: httpx.Request) -> httpx.Response:
            paths.append(str(request.url))
            if request.method == "POST":
                return httpx.Response(429)
            return httpx.Response(
                200,
                json={
                    "usage": {
                        "rolling": {"status": "ok"},
                        "weekly": {"status": "rate-limited", "resetsAt": "2026-12-14T00:00:00Z"},
                    }
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            with self.assertRaises(GoFailure) as error:
                await anext(stream_go(client, "fake-test-key", {}))
        self.assertEqual(paths, [COMPLETIONS_URL, USAGE_URL])
        self.assertEqual(error.exception.kind, "quota")
        self.assertEqual(error.exception.windows[0].window, "weekly")
        self.assertEqual(error.exception.windows[0].resets_at, "2026-12-14T00:00:00+00:00")

    async def test_pre_output_transient_response_retries_once_then_succeeds(self) -> None:
        calls = 0

        def reply(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(503, text="fake-test-key")
            return httpx.Response(200, text=_FINISH)

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            with self.assertLogs("maxd.providers._opencode_http", "WARNING") as logs:
                events = [event async for event in stream_go(client, "fake-test-key", {})]
        self.assertEqual(events, [GoDone("stop", None)])
        self.assertEqual(calls, 2)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("fake-test-key", logs.output[0])
        entry = json.loads(JsonFormatter().format(logs.records[0]))
        self.assertEqual(entry["message"], "opencode_go_transient_failure")
        self.assertEqual(entry["attempt"], 1)
        self.assertEqual(entry["status"], 503)
        self.assertIs(entry["retry"], True)

    async def test_partial_output_is_never_replayed(self) -> None:
        calls = 0

        def reply(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, stream=_DisconnectAfterText())

        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            stream = stream_go(client, "fake-test-key", {})
            self.assertEqual(await anext(stream), GoText("hi"))
            with self.assertRaises(GoFailure) as error:
                await anext(stream)
        self.assertEqual(error.exception.kind, "transient")
        self.assertEqual(calls, 1)

    async def test_env_provides_the_key_without_using_keychain(self) -> None:
        secrets = Secrets({"MAX_OPENCODE_GO_KEY": " fake-test-key\n"}, None)
        self.assertEqual(await secrets.get("opencode-go", "MAX_OPENCODE_GO_KEY"), "fake-test-key")
