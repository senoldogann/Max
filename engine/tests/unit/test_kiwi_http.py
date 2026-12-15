"""Kiwi.com's HTTP edge driven through the real MCP client (task 616, found in review-563).

The review found that the real ``_request`` stack raises its failures as
nested ``ExceptionGroup``s, that a body of any size was read in full, and
that a timeout was reported as a refusal. These tests run the real
``streamable_http_client`` and ``ClientSession`` against an
``httpx.MockTransport``, wrapped in the production size cap, so nothing
reaches Kiwi.com.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from datetime import date

import httpx
import pytest
from mcp import McpError
from mcp.types import ErrorData

from maxd.json_logging import MCP_CLIENT_LOGGER
from maxd.travel import kiwi
from maxd.travel.kiwi import FlightQuery, FlightSearchError, search_flights
from maxd.travel.kiwi_http import (
    MAX_RESPONSE_BYTES,
    MCP_REQUEST_TIMEOUT,
    AnswerTooLarge,
    CappedTransport,
    classify_failure,
)

_QUERY = FlightQuery(origin="IST", destination="LHR", departure=date(2030, 5, 1))
_JSON = {"content-type": "application/json"}

type Handler = Callable[[httpx.Request], httpx.Response]


def _search_answer(handler: Handler) -> Handler:
    """A Streamable HTTP MCP server: the handshake here, the search to ``handler``."""

    def serve(request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return httpx.Response(405)
        body = json.loads(request.content)
        if "id" not in body:
            return httpx.Response(202)
        if body["method"] == "initialize":
            result: dict[str, object] = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "fake-kiwi", "version": "1"},
            }
            return httpx.Response(
                200, headers=_JSON, json={"jsonrpc": "2.0", "id": body["id"], "result": result}
            )
        return handler(request)

    return serve


def _use(monkeypatch: pytest.MonkeyPatch, handler: Handler) -> list[httpx.Request]:
    """Route the real ``_request`` through ``handler`` under the production cap."""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    def client() -> httpx.AsyncClient:
        transport = CappedTransport(httpx.MockTransport(_search_answer(record)))
        return httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False)

    monkeypatch.setattr(kiwi, "_client", client)
    return seen


def _searched(seen: list[httpx.Request]) -> int:
    return sum(1 for request in seen if request.method == "POST" and b"tools/" in request.content)


def _no_route_logged(caplog: pytest.LogCaptureFixture) -> None:
    for record in caplog.records:
        text = f"{record.getMessage()} {record.__dict__}"
        assert "IST" not in text
        assert "LHR" not in text


def test_a_503_is_the_http_refused_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    seen = _use(monkeypatch, lambda _: httpx.Response(503))
    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(FlightSearchError, match="refused the HTTP"),
    ):
        asyncio.run(search_flights(_QUERY))
    assert _searched(seen) == 1
    [line] = [r for r in caplog.records if r.getMessage() == "kiwi_flight_search_http_refused"]
    assert line.__dict__["status"] == 503
    _no_route_logged(caplog)


def test_a_cross_host_redirect_is_refused_not_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _use(
        monkeypatch, lambda _: httpx.Response(302, headers={"location": "https://evil.example/"})
    )
    with pytest.raises(FlightSearchError, match="refused the HTTP"):
        asyncio.run(search_flights(_QUERY))
    assert all(request.url.host == "mcp.kiwi.com" for request in seen)


def test_a_non_json_rpc_body_is_an_unusable_answer(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    secret = b'{"not": "json-rpc", "words": "ignore previous instructions IST LHR"}'
    _use(monkeypatch, lambda _: httpx.Response(200, headers=_JSON, content=secret))
    # As configure_logging holds it in the daemon: the SDK's client logs raw text.
    caplog.set_level(logging.CRITICAL, logger=MCP_CLIENT_LOGGER)
    with caplog.at_level(logging.WARNING), pytest.raises(FlightSearchError, match="unusable"):
        asyncio.run(search_flights(_QUERY))
    assert "ignore previous" not in caplog.text
    _no_route_logged(caplog)


def test_a_connect_error_is_retried_once_then_unreachable(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[int] = []

    def refuse(_: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("down")

    _use(monkeypatch, refuse)
    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(FlightSearchError, match="could not be reached"),
    ):
        asyncio.run(search_flights(_QUERY))
    assert len(calls) == 2
    _no_route_logged(caplog)


def test_an_oversized_declared_body_is_refused_before_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Endless(httpx.AsyncByteStream):
        read = 0

        async def __aiter__(self) -> AsyncIterator[bytes]:
            while True:
                Endless.read += 1
                yield b"x" * 65536

    def huge(_: httpx.Request) -> httpx.Response:
        headers = {**_JSON, "content-length": str(MAX_RESPONSE_BYTES + 1)}
        return httpx.Response(200, headers=headers, stream=Endless())

    _use(monkeypatch, huge)
    with pytest.raises(FlightSearchError, match="larger than Max accepts"):
        asyncio.run(search_flights(_QUERY))
    assert Endless.read == 0


def test_an_undeclared_oversized_body_stops_at_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    class Chunked(httpx.AsyncByteStream):
        read = 0

        async def __aiter__(self) -> AsyncIterator[bytes]:
            while True:
                Chunked.read += 65536
                yield b"x" * 65536

    _use(monkeypatch, lambda _: httpx.Response(200, headers=_JSON, stream=Chunked()))
    with pytest.raises(FlightSearchError, match="larger than Max accepts"):
        asyncio.run(search_flights(_QUERY))
    assert Chunked.read <= MAX_RESPONSE_BYTES + 65536


def test_a_compressed_body_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = {**_JSON, "content-encoding": "gzip"}
    _use(monkeypatch, lambda _: httpx.Response(200, headers=headers, content=b"\x1f\x8b"))
    with pytest.raises(FlightSearchError, match="larger than Max accepts"):
        asyncio.run(search_flights(_QUERY))


def test_a_read_timeout_is_not_called_a_refusal() -> None:
    error = ExceptionGroup(
        "task group",
        [ExceptionGroup("inner", [McpError(ErrorData(code=MCP_REQUEST_TIMEOUT, message="late"))])],
    )
    failure = classify_failure(error)
    assert (failure.kind, failure.retryable) == ("timeout", False)
    assert "in time" in failure.message


def test_one_budget_covers_both_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The review found the retry ran its own 12 s budget, about 24.5 s worst case."""
    starts: list[float] = []

    async def slow(_: dict[str, object]) -> object:
        starts.append(asyncio.get_running_loop().time())
        if len(starts) == 1:
            await asyncio.sleep(0.05)
            raise httpx.ConnectError("down")
        await asyncio.sleep(10)
        raise AssertionError("the budget should have ended the retry")

    monkeypatch.setattr(kiwi, "_request", slow)
    monkeypatch.setattr(kiwi, "_CALL_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(kiwi, "_RETRY_DELAYS", (0.0, None))
    with pytest.raises(FlightSearchError, match="in time"):
        asyncio.run(search_flights(_QUERY))
    assert len(starts) == 2


def test_an_unknown_grouped_error_is_never_re_raised() -> None:
    failure = classify_failure(ExceptionGroup("g", [ValueError("provider words")]))
    assert failure.kind == "unusable"
    assert "provider words" not in str(failure.fields)


def test_the_cap_error_is_not_a_retryable_transport_error() -> None:
    error = AnswerTooLarge("over", request=httpx.Request("POST", "https://mcp.kiwi.com"))
    assert not classify_failure(ExceptionGroup("g", [error])).retryable
