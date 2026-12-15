"""The fetch connects to the checked address, and honours the rules around it (task 325).

The address rules are in ``maxd.net.addresses``; these tests pin what the
fetch does with them: one lookup per hop, the socket on the answer that was
checked, the page's own name in ``Host`` and in TLS, the default port only,
one deadline for the whole call, and the one refusal text that tells the
model nothing about this network. The redirect rule itself is pinned in
``test_fetch_redirects``.

The last group pins the body: one gzip or deflate coding, decoded under the
size cap, and a nested, unknown or truncated body refused rather than
expanded. Task 325 round 2.
"""

# The point of these tests is the private shape of one hop: the address the
# socket uses, the Host header, the TLS name and the redirect rule.
# pyright: reportPrivateUsage=false

import asyncio
import gzip
import logging
import os
import threading
import unittest
import zlib
from collections.abc import Awaitable, Callable, Generator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar, cast
from unittest.mock import patch

from maxd.net import fetch as fetch_module
from maxd.net.fetch import (
    MAX_BYTES,
    MAX_REDIRECTS,
    REFUSED_TEXT,
    TIMEOUT_SECONDS,
    TOTAL_TIMEOUT_SECONDS,
    Fetched,
    FetchError,
    FetchLimits,
    WebFetcher,
    _host_header,
    _request_url,
    _target,
)

_LIMITS = FetchLimits(
    timeout_seconds=TIMEOUT_SECONDS,
    total_timeout_seconds=TOTAL_TIMEOUT_SECONDS,
    max_bytes=MAX_BYTES,
    max_redirects=MAX_REDIRECTS,
)
_SHORT = FetchLimits(
    timeout_seconds=0.3,
    total_timeout_seconds=TOTAL_TIMEOUT_SECONDS,
    max_bytes=MAX_BYTES,
    max_redirects=MAX_REDIRECTS,
)
#: One whole slow call, shorter than the hop that would otherwise time out first.
_ONE_DEADLINE = FetchLimits(
    timeout_seconds=TIMEOUT_SECONDS,
    total_timeout_seconds=0.15,
    max_bytes=MAX_BYTES,
    max_redirects=MAX_REDIRECTS,
)
_PUBLIC = "93.184.216.34"
_LOCAL = "127.0.0.1"


@dataclass(frozen=True, slots=True)
class _Site:
    url: str
    host: str
    seen: list[str]
    accepts: list[str]


class _Handler(BaseHTTPRequestHandler):
    """A page, coded bodies, a drip, a redirect chain and an echo of the request."""

    requests: ClassVar[list[str]] = []
    encodings: ClassVar[list[str]] = []

    def _body(self, body: bytes, coding: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Encoding", coding)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        type(self).requests.append(f"{self.path} host={self.headers.get('Host')}")
        type(self).encodings.append(self.headers.get("Accept-Encoding", ""))
        if self.path == "/gzip":
            self._body(gzip.compress(b"\0" * (MAX_BYTES + 1024)), "gzip")
            return
        if self.path == "/nested":
            self._body(gzip.compress(gzip.compress(b"\0" * (MAX_BYTES + 1024))), "gzip, gzip")
            return
        if self.path == "/deflate":
            self._body(zlib.compress(b"merhaba deflate"), "deflate")
            return
        if self.path == "/brotli":
            self._body(b"not really brotli", "br")
            return
        if self.path == "/truncated":
            packed = gzip.compress(b"\0" * 4096)
            self._body(packed[: len(packed) - 8], "gzip")
            return
        if self.path == "/members":
            packed = gzip.compress(b"bir") + gzip.compress(b"iki")
            self._body(packed, "gzip")
            return
        if self.path == "/slow":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            for _ in range(100):
                self.wfile.write(b"a")
                self.wfile.flush()
                threading.Event().wait(0.05)
            return
        if self.path.startswith("/chain/"):
            step = int(self.path.rsplit("/", 1)[-1])
            self.send_response(302)
            self.send_header("Location", f"/chain/{step - 1}")
            self.end_headers()
            return
        if self.path == "/page":
            body = b"<html><body><p>merhaba</p></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"yok")

    def log_message(self, format: str, *args: object) -> None:
        return None


def _field(record: logging.LogRecord, name: str) -> str:
    """One field of a log record, which an event carries beside its message."""
    return cast(str, vars(record)[name])


def _serve() -> Generator[_Site]:
    """A local server on a free port, which only the test allowlist reaches."""
    _Handler.requests = []
    _Handler.encodings = []
    server = ThreadingHTTPServer((_LOCAL, 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = cast(tuple[str, int], server.server_address)
        yield _Site(f"http://{host}:{port}", host, _Handler.requests, _Handler.encodings)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class _FetchCase(unittest.IsolatedAsyncioTestCase):
    """One fetch against one local server, with the test allowlist on its host."""

    site: _Site

    async def asyncSetUp(self) -> None:
        generator = _serve()
        self.site = next(generator)
        self.addCleanup(generator.close)

    def fetcher(self, limits: FetchLimits) -> WebFetcher:
        return WebFetcher(frozenset({self.site.host}), limits)


def _resolver(
    answers: dict[int, tuple[str, ...]], calls: list[str]
) -> Callable[[str, int], Awaitable[tuple[str, ...]]]:
    """A resolver that answers each call with the next tuple, and records the name."""

    async def lookup(host: str, port: int) -> tuple[str, ...]:
        calls.append(host)
        return answers[min(len(calls), max(answers))]

    return lookup


class PinnedAddressTests(unittest.IsolatedAsyncioTestCase):
    """The socket goes to the checked answer, and the name is looked up once."""

    async def test_the_name_is_looked_up_once_and_the_request_goes_that_address(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: (_PUBLIC,)}, calls)
        with patch.object(fetch_module, "_lookup", lookup):
            target = await WebFetcher(frozenset(), _LIMITS)._approved("https://example.com/a?b=1")
        self.assertEqual(len(calls), 1)
        self.assertEqual(target.host, "example.com")
        self.assertEqual(target.address, _PUBLIC)
        self.assertEqual(_request_url(target), f"https://{_PUBLIC}/a?b=1")
        self.assertEqual(_host_header(target), "example.com")
        self.assertEqual(fetch_module._tls_name(target), {"sni_hostname": "example.com"})

    async def test_a_lookup_answer_that_is_site_local_is_refused(self) -> None:
        """A name that answers ``fec0::1`` is local, though Python calls it global (round 4)."""
        calls: list[str] = []
        lookup = _resolver({1: ("fec0::1",)}, calls)
        with (
            patch.object(fetch_module, "_lookup", lookup),
            self.assertRaises(FetchError) as refused,
        ):
            await WebFetcher(frozenset(), _LIMITS)._approved("https://example.com/")
        self.assertEqual(str(refused.exception), REFUSED_TEXT)

    async def test_a_private_answer_after_the_public_one_is_never_connected(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: (_PUBLIC,), 2: (_LOCAL,)}, calls)
        with patch.object(fetch_module, "_lookup", lookup):
            target = await WebFetcher(frozenset(), _LIMITS)._approved("http://rebind.test/")
        self.assertEqual(len(calls), 1)
        self.assertEqual(target.address, _PUBLIC)
        self.assertNotIn(_LOCAL, _request_url(target))

    async def test_an_answer_set_with_a_private_address_is_refused(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: (_PUBLIC, "169.254.169.254")}, calls)
        with patch.object(fetch_module, "_lookup", lookup), self.assertRaises(FetchError) as caught:
            await WebFetcher(frozenset(), _LIMITS)._approved("http://mixed.test/")
        self.assertEqual(str(caught.exception), REFUSED_TEXT)

    async def test_the_refusal_does_not_name_the_address(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: ("192.168.1.20",)}, calls)
        with patch.object(fetch_module, "_lookup", lookup), self.assertRaises(FetchError) as caught:
            await WebFetcher(frozenset(), _LIMITS)._approved("http://box.lan.test/x?q=1")
        self.assertEqual(str(caught.exception), REFUSED_TEXT)
        self.assertNotIn("192.168.1.20", str(caught.exception))
        self.assertNotIn("q=1", str(caught.exception))

    async def test_the_reason_is_logged_as_fields(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: ("192.168.1.20",)}, calls)
        with (
            patch.object(fetch_module, "_lookup", lookup),
            self.assertLogs("maxd.net.fetch", level="WARNING") as logs,
            self.assertRaises(FetchError),
        ):
            await WebFetcher(frozenset(), _LIMITS)._approved("http://box.test/x?q=1")
        record = logs.records[0]
        self.assertEqual(_field(record, "host"), "box.test")
        reason = _field(record, "reason")
        self.assertIn("192.168.1.20", reason)
        self.assertNotIn("q=1", reason)

    async def test_a_local_name_is_refused_before_any_lookup(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: (_PUBLIC,)}, calls)
        with patch.object(fetch_module, "_lookup", lookup), self.assertRaises(FetchError) as caught:
            await WebFetcher(frozenset(), _LIMITS)._approved("http://localhost/")
        self.assertEqual(str(caught.exception), REFUSED_TEXT)
        self.assertEqual(calls, [])


class AddressShapeTests(unittest.TestCase):
    """The usual port only, the one refusal for a local target, and the ASCII host."""

    def test_the_usual_port_is_filled_in(self) -> None:
        self.assertEqual(_target("http://example.com/").port, 80)
        self.assertEqual(_target("https://example.com/").port, 443)
        self.assertEqual(_target("https://example.com").path, "/")

    def test_the_path_keeps_its_query(self) -> None:
        self.assertEqual(_target("https://example.com/a/b?c=1").path, "/a/b?c=1")

    def test_a_local_target_gets_the_one_refusal_whatever_its_port(self) -> None:
        for url in (
            "http://192.168.1.1:8080/",
            "http://127.0.0.1:631/",
            "http://[::1]:5000/",
            "http://10.0.0.5:8080/router",
        ):
            with self.subTest(url=url), self.assertRaises(FetchError) as caught:
                asyncio.run(WebFetcher(frozenset(), _LIMITS)._approved(url))
            self.assertEqual(str(caught.exception), REFUSED_TEXT)
            self.assertNotIn("browser", str(caught.exception))

    def test_a_public_host_on_another_port_gets_the_browser_hint(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: (_PUBLIC,)}, calls)
        with patch.object(fetch_module, "_lookup", lookup), self.assertRaises(FetchError) as caught:
            asyncio.run(WebFetcher(frozenset(), _LIMITS)._approved("http://example.com:8080/"))
        self.assertIn("use the browser", str(caught.exception))
        self.assertEqual(calls, ["example.com"])

    def test_an_internationalised_name_is_used_in_its_ascii_form(self) -> None:
        calls: list[str] = []
        lookup = _resolver({1: (_PUBLIC,)}, calls)
        with patch.object(fetch_module, "_lookup", lookup):
            target = asyncio.run(WebFetcher(frozenset(), _LIMITS)._approved("http://münchen.de/x"))
        self.assertEqual(target.host, "xn--mnchen-3ya.de")
        self.assertEqual(calls, ["xn--mnchen-3ya.de"])
        self.assertEqual(_host_header(target), "xn--mnchen-3ya.de")

    def test_a_name_that_cannot_be_converted_is_refused(self) -> None:
        with self.assertRaises(FetchError) as caught:
            _target("http://a..de/")
        self.assertEqual(str(caught.exception), "That address is not a valid URL.")

    def test_credentials_in_the_address_are_refused(self) -> None:
        with self.assertRaises(FetchError):
            _target("https://user:secret@example.com/")

    def test_a_non_http_scheme_is_refused(self) -> None:
        with self.assertRaises(FetchError):
            _target("ftp://example.com/")


class FetchBehaviourTests(_FetchCase):
    """What one fetch does to a real body, a real clock and a real environment."""

    async def test_a_page_is_read_from_the_checked_address(self) -> None:
        fetched: Fetched = await self.fetcher(_LIMITS).get(f"{self.site.url}/page")
        self.assertEqual(fetched.status, 200)
        self.assertIn(b"merhaba", fetched.body)
        port = self.site.url.rsplit(":", 1)[-1]
        self.assertEqual(self.site.seen, [f"/page host={self.site.host}:{port}"])

    async def test_the_request_asks_for_one_gzip_or_deflate_layer(self) -> None:
        await self.fetcher(_LIMITS).get(f"{self.site.url}/page")
        self.assertEqual(self.site.accepts, ["gzip, deflate"])

    async def test_a_gzip_body_is_cut_at_the_size_limit(self) -> None:
        fetched: Fetched = await self.fetcher(_LIMITS).get(f"{self.site.url}/gzip")
        self.assertTrue(fetched.truncated)
        self.assertLessEqual(len(fetched.body), MAX_BYTES)

    async def test_a_nested_gzip_body_is_refused(self) -> None:
        with self.assertRaises(FetchError) as caught:
            await self.fetcher(_LIMITS).get(f"{self.site.url}/nested")
        self.assertEqual(str(caught.exception), fetch_module._BODY_TEXT)

    async def test_a_brotli_body_is_refused(self) -> None:
        with self.assertRaises(FetchError) as caught:
            await self.fetcher(_LIMITS).get(f"{self.site.url}/brotli")
        self.assertEqual(str(caught.exception), fetch_module._BODY_TEXT)

    async def test_a_truncated_gzip_body_is_refused(self) -> None:
        with self.assertRaises(FetchError) as caught:
            await self.fetcher(_LIMITS).get(f"{self.site.url}/truncated")
        self.assertEqual(str(caught.exception), fetch_module._BODY_TEXT)

    async def test_a_gzip_body_of_two_members_is_read(self) -> None:
        """A member is not a coding, so both members arrive, under the same cap."""
        fetched: Fetched = await self.fetcher(_LIMITS).get(f"{self.site.url}/members")
        self.assertEqual(fetched.body, b"biriki")

    async def test_one_deflate_layer_is_read(self) -> None:
        fetched: Fetched = await self.fetcher(_LIMITS).get(f"{self.site.url}/deflate")
        self.assertEqual(fetched.body, b"merhaba deflate")
        self.assertFalse(fetched.truncated)

    async def test_a_slow_body_gives_up_on_the_hop_budget(self) -> None:
        with self.assertRaises(FetchError) as caught:
            await self.fetcher(_SHORT).get(f"{self.site.url}/slow")
        self.assertIn("did not answer within", str(caught.exception))

    async def test_the_whole_call_has_one_deadline(self) -> None:
        with self.assertRaises(FetchError) as caught:
            await self.fetcher(_ONE_DEADLINE).get(f"{self.site.url}/slow")
        self.assertIn("took longer than", str(caught.exception))

    async def test_a_proxy_in_the_environment_is_ignored(self) -> None:
        with patch.dict(
            os.environ, {"HTTP_PROXY": "http://10.0.0.1:9", "ALL_PROXY": "http://10.0.0.1:9"}
        ):
            fetched: Fetched = await self.fetcher(_LIMITS).get(f"{self.site.url}/page")
        self.assertEqual(fetched.status, 200)

    async def test_a_local_server_is_never_reached_without_the_allowlist(self) -> None:
        with self.assertRaises(FetchError) as caught:
            await WebFetcher(frozenset(), _LIMITS).get(f"{self.site.url}/page")
        # A local target gets the one refusal, whatever port it names.
        self.assertEqual(str(caught.exception), REFUSED_TEXT)
        self.assertEqual(self.site.seen, [])

    async def test_an_unauthorized_redirect_hop_is_never_fetched(self) -> None:
        """Task 626 review: authorize is asked before every hop, so a
        redirect cannot reach an address the caller refused."""
        asked: list[str] = []

        async def authorize(url: str) -> bool:
            asked.append(url)
            return url.endswith("/chain/2")

        with self.assertRaises(FetchError):
            await self.fetcher(_LIMITS).get(f"{self.site.url}/chain/2", authorize)
        self.assertEqual(asked, [f"{self.site.url}/chain/2", f"{self.site.url}/chain/1"])
        self.assertEqual(len(self.site.seen), 1)
        self.assertTrue(self.site.seen[0].startswith("/chain/2 "))

    async def test_a_request_keeps_the_path_and_query_it_was_given(self) -> None:
        fetched: Fetched = await self.fetcher(_LIMITS).get(f"{self.site.url}/page?x=1")
        self.assertEqual(fetched.status, 404)
        self.assertEqual(len(self.site.seen), 1)
        self.assertTrue(self.site.seen[0].startswith("/page?x=1 "))
