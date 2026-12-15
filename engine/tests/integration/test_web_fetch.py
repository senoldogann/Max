"""Integration tests: web_fetch against a real local HTTP server (task 325).

The server binds 127.0.0.1, which the guard refuses by default, so the
fixture passes the host in the fetcher's test-only allowlist. No product
code names a host: ``WebFetchTools.on_this_mac`` passes an empty set.

The PDF path runs through a stand-in reader here, because PDFKit exists
only on the Mac; the real reader is checked on the Mac (t3's run).
"""

import asyncio
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.web_fetch import WebFetchTools
from maxd.net.fetch import (
    MAX_BYTES,
    MAX_REDIRECTS,
    REFUSED_TEXT,
    TIMEOUT_SECONDS,
    TOTAL_TIMEOUT_SECONDS,
    FetchLimits,
    WebFetcher,
)
from support.gates import FullAutoGate

_RUN = RunContext("current-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
_LIMITS = FetchLimits(
    timeout_seconds=TIMEOUT_SECONDS,
    total_timeout_seconds=TOTAL_TIMEOUT_SECONDS,
    max_bytes=MAX_BYTES,
    max_redirects=MAX_REDIRECTS,
)
_PAGE = (
    b"<!doctype html><html><head><title>Kahve Rehberi</title></head><body>"
    b"<nav>Giris yap</nav>"
    b"<main><h1>Kahve</h1><p>Kahve demleme ile baslar.</p></main>"
    b"<footer>Telif 2026</footer></body></html>"
)
_ANSWERS: dict[str, tuple[int, str, bytes]] = {
    "/page": (200, "text/html; charset=utf-8", _PAGE),
    "/plain": (200, "text/plain; charset=utf-8", "düz metin".encode()),
    "/doc.pdf": (200, "application/pdf", b"%PDF-1.7\n1 0 obj\n"),
    "/binary": (200, "application/octet-stream", b"\x00\x01\x02"),
    "/missing": (404, "text/html", b"<p>yok</p>"),
}


class _Handler(BaseHTTPRequestHandler):
    """The four answers of the test site, plus two redirects."""

    def do_GET(self) -> None:
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/page")
            self.end_headers()
            return
        if self.path == "/away":
            self.send_response(302)
            self.send_header("Location", "http://10.255.255.1/page")
            self.end_headers()
            return
        status, media_type, body = _ANSWERS.get(self.path, (404, "text/plain", b"yok"))
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return None


@dataclass(frozen=True, slots=True)
class _Site:
    url: str


@pytest.fixture
def site() -> Iterator[_Site]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = cast(tuple[str, int], server.server_address)
        yield _Site(f"http://{host}:{port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _tools(allow: frozenset[str], pdf_text: str) -> WebFetchTools:
    async def read(data: bytes) -> str:
        """The stand-in PDF reader: awaited, as the real worker is."""
        return pdf_text

    return WebFetchTools(FullAutoGate(), WebFetcher(allow, _LIMITS), read)


def _fetch(tools: WebFetchTools, url: str, mode: str) -> ToolResult:
    arguments: JsonObject = {"url": url, "mode": mode}
    return asyncio.run(tools.fetch(_RUN, arguments))


def test_a_page_is_fetched_and_read(site: _Site) -> None:
    result = _fetch(_tools(frozenset({"127.0.0.1"}), ""), f"{site.url}/page", "text")
    assert not result.is_error, result.text
    assert "Kahve Rehberi" in result.text
    assert "# Kahve" in result.text
    assert "Telif 2026" not in result.text


def test_extract_mode_reads_the_main_region_of_the_page(site: _Site) -> None:
    tools = _tools(frozenset({"127.0.0.1"}), "")
    whole = _fetch(tools, f"{site.url}/page", "text")
    main = _fetch(tools, f"{site.url}/page", "extract")
    assert not main.is_error, main.text
    assert "# Kahve" in main.text
    assert len(main.text) <= len(whole.text)


def test_a_plain_text_file_is_read_as_it_is(site: _Site) -> None:
    result = _fetch(_tools(frozenset({"127.0.0.1"}), ""), f"{site.url}/plain", "text")
    assert not result.is_error, result.text
    assert "düz metin" in result.text


def test_a_pdf_is_read_through_the_pdf_reader(site: _Site) -> None:
    result = _fetch(
        _tools(frozenset({"127.0.0.1"}), "Sözleşme metni"), f"{site.url}/doc.pdf", "text"
    )
    assert not result.is_error, result.text
    assert "Sözleşme metni" in result.text


def test_a_redirect_is_followed_and_named(site: _Site) -> None:
    result = _fetch(_tools(frozenset({"127.0.0.1"}), ""), f"{site.url}/redirect", "text")
    assert not result.is_error, result.text
    assert "# Kahve" in result.text
    assert f"Redirected from {site.url}/redirect" in result.text


def test_a_redirect_to_a_private_address_stops_the_fetch(site: _Site) -> None:
    result = _fetch(_tools(frozenset({"127.0.0.1"}), ""), f"{site.url}/away", "text")
    assert result.is_error
    assert result.text == REFUSED_TEXT


def test_a_missing_page_reports_its_status(site: _Site) -> None:
    result = _fetch(_tools(frozenset({"127.0.0.1"}), ""), f"{site.url}/missing", "text")
    assert result.is_error
    assert "HTTP 404" in result.text


def test_a_binary_file_is_refused(site: _Site) -> None:
    result = _fetch(_tools(frozenset({"127.0.0.1"}), ""), f"{site.url}/binary", "text")
    assert result.is_error
    assert "not text" in result.text


def test_the_guard_refuses_the_loopback_server_without_the_test_allowlist(site: _Site) -> None:
    result = _fetch(_tools(frozenset(), ""), f"{site.url}/page", "text")
    assert result.is_error
    # A local target gets the one refusal, whatever port the fixture sits on.
    assert result.text == REFUSED_TEXT
    assert "browser" not in result.text
