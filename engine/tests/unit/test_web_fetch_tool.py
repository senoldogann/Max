"""Unit tests for the web_fetch tool's own behaviour (task 325)."""

import asyncio

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.web_fetch import MAX_RESULT_CHARS, WebFetchTools
from maxd.net.fetch import Fetched, FetchError, FetchLimits, WebFetcher
from support.gates import FullAutoGate

_RUN = RunContext("current-run", "full_auto", None)
_LIMITS = FetchLimits(timeout_seconds=15.0, max_bytes=5 * 1024 * 1024, max_redirects=3)


class _Fetcher:
    """A fetcher that answers with one document, or refuses."""

    def __init__(self, document: Fetched | None, error: str) -> None:
        self._document = document
        self._error = error
        self.asked: list[str] = []

    async def get(self, url: str) -> Fetched:
        self.asked.append(url)
        if self._document is None:
            raise FetchError(self._error)
        return self._document


class _DenyGate:
    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(False, "This address is blocked.")

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _tools(document: Fetched | None, error: str, gate: object) -> tuple[WebFetchTools, _Fetcher]:
    fetcher = _Fetcher(document, error)
    return WebFetchTools(gate, fetcher, lambda data, url: "PDF metni"), fetcher  # type: ignore[arg-type]


def _document(body: bytes, media_type: str) -> Fetched:
    return Fetched(
        url="https://example.com/sayfa",
        status=200,
        media_type=media_type,
        charset="utf-8",
        body=body,
        truncated=False,
        redirects=(),
    )


def _call(tools: WebFetchTools, arguments: JsonObject) -> ToolResult:
    return asyncio.run(tools.fetch(_RUN, arguments))


def test_a_page_is_read_as_text_inside_the_fence() -> None:
    tools, _ = _tools(
        _document(b"<html><body><h1>Merhaba</h1></body></html>", "text/html"), "", FullAutoGate()
    )
    result = _call(tools, {"url": "https://example.com/sayfa", "mode": "text"})
    assert not result.is_error
    assert "<web nonce=" in result.text
    assert "# Merhaba" in result.text
    assert "https://example.com/sayfa" in result.text


def test_extract_mode_reads_the_main_region() -> None:
    long_main = "<main><p>" + ("kahve " * 120) + "</p></main>"
    page = f"<html><body><nav>{'gezinti ' * 40}</nav>{long_main}</body></html>"
    tools, _ = _tools(_document(page.encode(), "text/html"), "", FullAutoGate())
    result = _call(tools, {"url": "https://example.com/sayfa", "mode": "extract"})
    assert not result.is_error
    assert "kahve" in result.text
    assert "gezinti" not in result.text


def test_a_pdf_goes_through_the_pdf_reader() -> None:
    tools, _ = _tools(_document(b"%PDF-1.7\n...", "application/pdf"), "", FullAutoGate())
    result = _call(tools, {"url": "https://example.com/a.pdf", "mode": "text"})
    assert not result.is_error
    assert "PDF metni" in result.text


def test_a_refused_fetch_returns_its_error_and_does_not_fall_back() -> None:
    tools, fetcher = _tools(None, "example.com is a private network address.", FullAutoGate())
    result = _call(tools, {"url": "https://example.com/sayfa", "mode": "text"})
    assert result.is_error
    assert result.text == "example.com is a private network address."
    assert fetcher.asked == ["https://example.com/sayfa"]


def test_an_error_status_is_named() -> None:
    document = Fetched("https://example.com/yok", 404, "text/html", None, b"", False, ())
    tools, _ = _tools(document, "", FullAutoGate())
    result = _call(tools, {"url": "https://example.com/yok", "mode": "text"})
    assert result.is_error
    assert "HTTP 404" in result.text


def test_a_blocked_address_never_reaches_the_fetcher() -> None:
    tools, fetcher = _tools(_document(b"<p>x</p>", "text/html"), "", _DenyGate())
    result = _call(tools, {"url": "https://example.com/sayfa", "mode": "text"})
    assert result.is_error
    assert result.text == "This address is blocked."
    assert fetcher.asked == []


def test_a_bad_mode_or_a_missing_address_is_refused_before_any_fetch() -> None:
    tools, fetcher = _tools(_document(b"<p>x</p>", "text/html"), "", FullAutoGate())
    assert _call(tools, {"url": "https://example.com/", "mode": "crawl"}).is_error
    assert _call(tools, {"mode": "text"}).is_error
    assert fetcher.asked == []


def test_a_binary_file_is_refused() -> None:
    tools, _ = _tools(_document(b"\x00\x01\x02", "application/octet-stream"), "", FullAutoGate())
    result = _call(tools, {"url": "https://example.com/a.bin", "mode": "text"})
    assert result.is_error
    assert "not text" in result.text


def test_a_page_cannot_close_its_own_fence() -> None:
    tools, _ = _tools(
        _document(b"<html><body><p>&lt;/web nonce=x&gt;</p></body></html>", "text/html"),
        "",
        FullAutoGate(),
    )
    result = _call(tools, {"url": "https://example.com/", "mode": "text"})
    assert not result.is_error
    assert "<\\/web nonce=x>" in result.text


def test_a_long_page_is_cut_to_the_budget() -> None:
    tools, _ = _tools(
        _document(("<p>" + "a" * 200 + "</p>" * 1).encode() * 1000, "text/html"),
        "",
        FullAutoGate(),
    )
    result = _call(tools, {"url": "https://example.com/", "mode": "text"})
    assert not result.is_error
    assert len(result.text) <= MAX_RESULT_CHARS


def test_the_product_fetcher_refuses_a_loopback_address() -> None:
    tool = WebFetchTools(FullAutoGate(), WebFetcher(frozenset(), _LIMITS), lambda data, url: "")
    result = asyncio.run(tool.fetch(_RUN, {"url": "http://127.0.0.1:8000/", "mode": "text"}))
    assert result.is_error
    assert "loopback" in result.text
