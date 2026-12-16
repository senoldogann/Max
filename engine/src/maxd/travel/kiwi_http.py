"""The HTTP edge of the Kiwi.com MCP client: a size cap and one error mapping.

Every response body the MCP client reads from Kiwi.com passes through
:class:`CappedTransport`: a declared ``Content-Length`` over
:data:`MAX_RESPONSE_BYTES` is refused before any byte is read, a POST
answer is read into memory only up to the cap, and a long-lived GET stream
stops at the same cap. Compressed bodies are refused, so the cap counts
the bytes that are parsed.

The MCP client raises its failures from inside nested task groups, so the
real stack reaches :func:`maxd.travel.kiwi.search_flights` as an
``ExceptionGroup``. :func:`classify_failure` flattens any error, grouped
or not, into one :class:`Failure` whose message is safe to show the model
and whose log fields carry only types, codes and statuses.
"""

from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Literal, cast, override

import httpx2
from mcp import MCPError
from mcp.client.streamable_http import StreamableHTTPError

#: The most bytes one Kiwi.com response body may carry.
MAX_RESPONSE_BYTES: int = 2_000_000
#: The MCP SDK's own code for a request that waited past its read timeout.
MCP_REQUEST_TIMEOUT: int = int(httpx2.codes.REQUEST_TIMEOUT)
#: JSON-RPC's parse error, which mcp 2.x raises for a malformed answer body.
MCP_PARSE_ERROR: int = -32700
_TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (
    httpx2.TransportError,
    StreamableHTTPError,
)

type FailureKind = Literal["transport", "timeout", "refused", "http", "too_large", "unusable"]


class AnswerTooLarge(httpx2.RequestError):
    """A Kiwi.com body over :data:`MAX_RESPONSE_BYTES`, or a compressed one."""


class UnusableAnswer(Exception):
    """A frame the MCP client could not parse; it names only the error type."""


@dataclass(frozen=True, slots=True)
class Failure:
    """One failed attempt: its kind, the model's message and the log line."""

    kind: FailureKind
    message: str
    event: str
    fields: dict[str, object]

    @property
    def retryable(self) -> bool:
        """Only a pure connection failure is tried again."""
        return self.kind == "transport"


def _leaves(error: BaseException) -> Iterator[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        group = cast("BaseExceptionGroup[BaseException]", error)
        for inner in group.exceptions:
            yield from _leaves(inner)
    else:
        yield error


def classify_failure(error: BaseException) -> Failure:
    """Map one failure, possibly nested in exception groups, to a short tool error."""
    leaves = list(_leaves(error))
    names = sorted({type(leaf).__name__ for leaf in leaves})
    if any(isinstance(leaf, AnswerTooLarge) for leaf in leaves):
        return Failure(
            "too_large",
            "Kiwi.com sent a flight-search answer larger than Max accepts.",
            "kiwi_flight_search_too_large",
            {"limit_bytes": MAX_RESPONSE_BYTES},
        )
    statuses = [leaf for leaf in leaves if isinstance(leaf, httpx2.HTTPStatusError)]
    if statuses:
        return Failure(
            "http",
            "Kiwi.com refused the HTTP request for flight search.",
            "kiwi_flight_search_http_refused",
            {"status": statuses[0].response.status_code},
        )
    refusals = [leaf for leaf in leaves if isinstance(leaf, MCPError)]
    if any(refusal.error.code == MCP_REQUEST_TIMEOUT for refusal in refusals):
        return Failure(
            "timeout",
            "Kiwi.com did not answer the flight search in time.",
            "kiwi_flight_search_timed_out",
            {"code": MCP_REQUEST_TIMEOUT},
        )
    if any(refusal.error.code == MCP_PARSE_ERROR for refusal in refusals):
        return Failure(
            "unusable",
            "Kiwi.com returned an unusable flight-search answer.",
            "kiwi_flight_search_unusable",
            {"code": MCP_PARSE_ERROR},
        )
    if refusals:
        return Failure(
            "refused",
            "Kiwi.com refused the flight search.",
            "kiwi_flight_search_refused",
            {"code": refusals[0].error.code},
        )
    if leaves and all(isinstance(leaf, _TRANSPORT_ERRORS) for leaf in leaves):
        return Failure(
            "transport",
            "Kiwi.com flight search could not be reached.",
            "kiwi_flight_search_failed",
            {"error": names},
        )
    return Failure(
        "unusable",
        "Kiwi.com returned an unusable flight-search answer.",
        "kiwi_flight_search_unusable",
        {"error": names},
    )


def _declared_too_large(response: httpx2.Response) -> bool:
    declared = response.headers.get("content-length", "").strip()
    return declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES


def _compressed(response: httpx2.Response) -> bool:
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    return encoding not in {"", "identity"}


class _CappedStream(httpx2.AsyncByteStream):
    """A response stream that stops with :class:`AnswerTooLarge` past the cap."""

    def __init__(self, inner: httpx2.AsyncByteStream, request: httpx2.Request) -> None:
        self._inner = inner
        self._request = request

    @override
    async def __aiter__(self) -> AsyncIterator[bytes]:
        seen = 0
        async for chunk in self._inner:
            seen += len(chunk)
            if seen > MAX_RESPONSE_BYTES:
                raise AnswerTooLarge("Kiwi.com response over the size cap", request=self._request)
            yield chunk

    @override
    async def aclose(self) -> None:
        await self._inner.aclose()


class CappedTransport(httpx2.AsyncBaseTransport):
    """An HTTP transport whose response bodies never exceed :data:`MAX_RESPONSE_BYTES`."""

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        self._inner = inner

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self._inner.handle_async_request(request)
        if _declared_too_large(response) or _compressed(response):
            await response.aclose()
            raise AnswerTooLarge("Kiwi.com response refused before reading", request=request)
        if response.status_code >= 300:
            # mcp 2.x folds non-2xx responses into a generic MCPError; keep the
            # HTTP failure distinct so classify_failure reports its status.
            await response.aclose()
            raise httpx2.HTTPStatusError(
                f"HTTP status {response.status_code}", request=request, response=response
            )
        stream = _CappedStream(response.stream, request)  # pyright: ignore[reportArgumentType]
        if request.method != "POST":
            # The GET stream stays open for server notifications; cap it as it flows.
            response.stream = stream
            return response
        body = b"".join([chunk async for chunk in stream])
        await stream.aclose()
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            content=body,
            extensions=response.extensions,
            request=request,
        )

    @override
    async def aclose(self) -> None:
        await self._inner.aclose()


def kiwi_http_client(timeout_seconds: float) -> httpx2.AsyncClient:
    """The client for Kiwi.com: no redirects, no environment proxies, capped bodies."""
    return httpx2.AsyncClient(
        transport=CappedTransport(httpx2.AsyncHTTPTransport(trust_env=False)),
        timeout=timeout_seconds,
        follow_redirects=False,
        trust_env=False,
        headers={"Accept-Encoding": "identity"},
    )
