"""Task 374: the Go ``web_fetch`` reaches public addresses only, as the Claude one does.

The tool is the product one (``WebFetchTools.on_this_mac``), reached through a
real Go stream: the model proposes a private, loopback, link-local or tailnet
address, or a public name that resolves or redirects to one, and the tool
answers the one refusal text without a connection to that address.
"""

# The redirect and lookup cases replace the fetch's own private seams.
# pyright: reportPrivateUsage=false

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import cast
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.registry import ToolRegistry
from maxd.agent.tools.web_fetch import WebFetchTools
from maxd.api import go_run
from maxd.live.handoff import OwnerControl
from maxd.net import fetch
from maxd.net.fetch import REFUSED_TEXT, WebFetcher
from maxd.providers.base import ChatMessage, Error, ProviderPrompt
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from support.gates import FullAutoGate

_PUBLIC_NAME = "public.example"
_PUBLIC_ADDRESS = "93.184.216.34"
_TAILNET_NAME = "laptop.tail1234.ts.net"

_REFUSED_BY_RULE: tuple[str, ...] = (
    "http://127.0.0.1/",
    "http://127.1/",
    "http://2130706433/",
    "http://0x7f.0.0.1/",
    "http://0177.0.0.1/",
    "http://localhost/",
    "http://printer.local/",
    "http://metadata.internal/",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/",
    "http://172.16.0.1/",
    "http://192.168.1.1/",
    "http://100.64.0.1/",
    "http://100.100.100.100/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://[fe80::1]/",
    "http://[fd7a:115c:a1e0::1]/",
    "http://0.0.0.0/",
    "https://127.0.0.1/",
)

_PRIVATE_ANSWERS: dict[str, tuple[str, ...]] = {
    _TAILNET_NAME: ("100.101.102.103",),
    "rebind.example": ("127.0.0.1",),
    "mixed.example": (_PUBLIC_ADDRESS, "10.0.0.1"),
    "metadata.example": ("169.254.169.254",),
}

_REDIRECT_TARGETS: tuple[str, ...] = (
    "http://127.0.0.1/",
    "https://127.0.0.1/",
    "https://169.254.169.254/latest/meta-data/",
    "https://10.0.0.5/",
    "https://100.100.100.100/",
    "https://[::1]/",
    "https://[fd7a:115c:a1e0::1]/",
    "https://localhost/",
    f"https://{_TAILNET_NAME}/",
)


def _reply(call: Mapping[str, object] | None) -> httpx.Response:
    delta: dict[str, object] = {"tool_calls": [call]} if call else {"content": "done"}
    finish = "tool_calls" if call else "stop"
    chunk = json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
    return httpx.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")


async def _lookup(host: str, port: int) -> tuple[str, ...] | None:
    answers = {_PUBLIC_NAME: (_PUBLIC_ADDRESS,), **_PRIVATE_ANSWERS}
    return answers.get(host)


def _redirecting_once(
    target: str, requested: list[str]
) -> Callable[
    [WebFetcher, fetch._Target], Awaitable[tuple[int, str | None, str, str | None, bytes, bool]]
]:
    """A hop that answers 302 to ``target`` and records the host it was asked to connect."""

    async def once(
        _self: WebFetcher, hop: fetch._Target
    ) -> tuple[int, str | None, str, str | None, bytes, bool]:
        requested.append(hop.host)
        return 302, target, "text/html", None, b"", False

    return once


class GoPublicSsrfTests(IsolatedAsyncioTestCase):
    async def _tool_message(self, url: str) -> str:
        """What the model reads after it asks the Go tool for ``url``."""
        bodies: list[dict[str, object]] = []
        call = {
            "index": 0,
            "id": "read-0",
            "type": "function",
            "function": {
                "name": "web_fetch",
                "arguments": json.dumps({"url": url, "mode": "text"}),
            },
        }
        replies = [_reply(call), _reply(None)]

        def intercept(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            return replies.pop(0)

        registry: ToolRegistry = WebFetchTools.on_this_mac(FullAutoGate()).registry()
        access = go_run.GoToolAccess()
        tools = go_run.GoTools(access, registry, OwnerControl())
        run = RunContext("ssrf-run", "full_auto", None, "ssrf-chat", ConversationTaint(False))
        prompt = ProviderPrompt([ChatMessage("user", "Read this page.")], "Read public pages.")
        async with httpx.AsyncClient(transport=httpx.MockTransport(intercept)) as client:
            provider = OpenCodeGo(
                client, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ()
            )
            with access.lease(run):
                events = [event async for event in tools.stream(provider, prompt, run)]
        self.assertFalse([event for event in events if isinstance(event, Error)], events)
        messages = cast(list[dict[str, str]], bodies[1]["messages"])
        return messages[-1]["content"]

    async def test_private_loopback_link_local_and_tailnet_addresses_are_refused(self) -> None:
        with patch.object(fetch, "_lookup", _lookup):
            for url in _REFUSED_BY_RULE:
                with self.subTest(url=url):
                    self.assertEqual(await self._tool_message(url), REFUSED_TEXT)

    async def test_a_public_name_that_resolves_to_a_private_address_is_refused(self) -> None:
        with patch.object(fetch, "_lookup", _lookup):
            for host in _PRIVATE_ANSWERS:
                with self.subTest(host=host):
                    self.assertEqual(await self._tool_message(f"https://{host}/"), REFUSED_TEXT)

    async def test_a_redirect_to_a_private_address_is_refused_before_it_is_requested(
        self,
    ) -> None:
        for target in _REDIRECT_TARGETS:
            requested: list[str] = []
            with (
                self.subTest(target=target),
                patch.object(fetch, "_lookup", _lookup),
                patch.object(WebFetcher, "_once", _redirecting_once(target, requested)),
            ):
                scheme = target.split(":", 1)[0]
                result = await self._tool_message(f"{scheme}://{_PUBLIC_NAME}/start")
                self.assertEqual(result, REFUSED_TEXT)
                self.assertEqual(requested, [_PUBLIC_NAME])
