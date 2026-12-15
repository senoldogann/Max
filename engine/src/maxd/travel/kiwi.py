"""The public Kiwi.com flight-search MCP, with its search response validated at the edge.

The one remote method Max calls is the read-only ``search-flight`` of
``https://mcp.kiwi.com``, reached with the MCP client over Streamable HTTP.
Redirects are off and the environment's proxies are ignored, so the request
stays on the named HTTPS host. The provider's answer is untrusted: every
field Max reads is validated here, and a schema drift is an error rather
than a guess. Only offers that match the asked airports, dates and bags
come back, sorted by price.
"""

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Self, cast
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession, McpError
from mcp.client.streamable_http import StreamableHTTPError, streamable_http_client
from mcp.types import CallToolResult, TextContent
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

KIWI_NAME: str = "Kiwi.com"
KIWI_ENDPOINT: str = "https://mcp.kiwi.com"
#: The endpoint's host, as a tool step may name it.
KIWI_HOST: str = "mcp.kiwi.com"
_SEARCH: str = "search-flight"
_HTTP_TIMEOUT_SECONDS: float = 8.0
_READ_TIMEOUT_SECONDS: float = 8.0
_CALL_TIMEOUT_SECONDS: float = 12.0
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    httpx.TransportError,
    StreamableHTTPError,
    TimeoutError,
)
_CONNECTION_ERRORS: tuple[type[Exception], ...] = (*_TRANSPORT_ERRORS, ExceptionGroup)
_LOG = logging.getLogger(__name__)

type Airport = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
type Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
type Cabin = Literal["M", "W", "C", "F"]


class FlightSearchError(Exception):
    """A flight search that failed, with a message safe to show the model."""


class _ProviderAnswer(BaseModel):
    """What Max reads of the provider's answer; fields it does not read are left out."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class FlightQuery(BaseModel):
    """One flight search: fixed dates, an adult party and the same hold bags per traveller."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    origin: Airport
    destination: Airport
    departure: date
    returning: date | None = None
    adults: int = Field(default=1, ge=1, le=9)
    checked_bags_per_adult: int = Field(default=0, ge=0, le=2)
    cabin: Cabin = "M"
    currency: Currency = "EUR"

    @model_validator(mode="after")
    def check_route(self) -> Self:
        if self.origin == self.destination:
            raise ValueError("origin and destination must differ")
        if self.returning is not None and self.returning < self.departure:
            raise ValueError("return date must be on or after departure")
        return self


class Baggage(_ProviderAnswer):
    personal_item: int = Field(alias="personalItem", strict=True, ge=0, le=99)
    cabin_bag: int = Field(alias="cabinBag", strict=True, ge=0, le=99)
    checked_bag: int = Field(alias="checkedBag", strict=True, ge=0, le=99)


class Leg(_ProviderAnswer):
    route: tuple[Airport, ...] = Field(min_length=2, max_length=8)
    departure: datetime = Field(alias="departureTime")


class Offer(_ProviderAnswer):
    price: float = Field(strict=True, gt=0, le=1e9, allow_inf_nan=False)
    url: str = Field(alias="bookingUrl", max_length=2000)
    baggage: Baggage
    outbound: Leg
    inbound: Leg | None

    @field_validator("url")
    @classmethod
    def provider_link(cls, url: str) -> str:
        if any(char.isspace() or ord(char) < 32 or char == "\\" for char in url):
            raise ValueError("invalid whitespace or control character in Kiwi.com offer link")
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc not in {"kiwi.com", "www.kiwi.com"}
            or not parts.path.strip("/")
        ):
            raise ValueError("expected a Kiwi.com HTTPS offer link")
        return url


class SearchResult(_ProviderAnswer):
    currency: Currency
    offers: tuple[Offer, ...] = Field(alias="itineraries", max_length=100)


_SEARCH_RESULT: TypeAdapter[SearchResult] = TypeAdapter(SearchResult)


def provider_arguments(query: FlightQuery) -> dict[str, object]:
    """Translate fixed dates and an adult party with the same hold-bag allowance per traveller."""
    arguments: dict[str, object] = {
        "flyFrom": query.origin,
        "flyTo": query.destination,
        "departureDate": query.departure.strftime("%d/%m/%Y"),
        "adults": query.adults,
        "adults_hold_bags": [query.checked_bags_per_adult for _ in range(query.adults)],
        "cabinClass": query.cabin,
        "currency": query.currency,
    }
    if query.returning is not None:
        arguments["returnDate"] = query.returning.strftime("%d/%m/%Y")
    return arguments


def _match_leg(leg: Leg, origin: str, destination: str, day: date) -> bool:
    return leg.route[0] == origin and leg.route[-1] == destination and leg.departure.date() == day


def _matches(offer: Offer, query: FlightQuery) -> bool:
    if not _match_leg(offer.outbound, query.origin, query.destination, query.departure):
        return False
    if offer.baggage.checked_bag < query.adults * query.checked_bags_per_adult:
        return False
    if query.returning is None:
        return offer.inbound is None
    return offer.inbound is not None and _match_leg(
        offer.inbound, query.destination, query.origin, query.returning
    )


def parse_search(answer: CallToolResult, query: FlightQuery) -> SearchResult:
    """Keep only the asked airports, dates and bags. Treat schema drift as an error."""
    context: dict[str, str] = {
        "provider": KIWI_NAME,
        "route": f"{query.origin}-{query.destination}",
    }
    if answer.isError:
        raise FlightSearchError("Kiwi.com reported a flight search error.")
    try:
        if answer.structuredContent is not None:
            result = _SEARCH_RESULT.validate_python(answer.structuredContent)
        else:
            text = next(
                (item.text for item in answer.content if isinstance(item, TextContent)), None
            )
            if text is None:
                raise FlightSearchError("Kiwi.com returned no flight-search data.")
            result = _SEARCH_RESULT.validate_json(text)
    except ValidationError as error:
        # Error locations identify schema drift. Raw input could carry
        # instructions or private data.
        _LOG.warning(
            "kiwi_flight_search_invalid_response",
            extra={
                **context,
                "fields": [".".join(map(str, issue["loc"])) for issue in error.errors()[:5]],
            },
        )
        raise FlightSearchError("Kiwi.com returned an invalid flight-search response.") from error
    if result.currency != query.currency:
        raise FlightSearchError("Kiwi.com returned a different currency.")
    matching: tuple[Offer, ...] = tuple(offer for offer in result.offers if _matches(offer, query))
    if result.offers and not matching:
        raise FlightSearchError(
            "Kiwi.com returned no offers matching the exact route, dates and bags."
        )
    return result.model_copy(
        update={"offers": tuple(sorted(matching, key=lambda offer: offer.price))}
    )


async def _request(arguments: dict[str, object]) -> CallToolResult:
    async with (
        httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False
        ) as http,
        streamable_http_client(KIWI_ENDPOINT, http_client=http) as (read, write, _),
        ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=_READ_TIMEOUT_SECONDS)
        ) as session,
    ):
        await session.initialize()
        return await session.call_tool(_SEARCH, arguments)


async def search_flights(query: FlightQuery) -> SearchResult:
    """Call the single read-only search method, retrying one transport failure with backoff."""
    arguments = provider_arguments(query)
    for delay in (0.5, 0.0):
        try:
            async with asyncio.timeout(_CALL_TIMEOUT_SECONDS):
                return parse_search(await _request(arguments), query)
        except _CONNECTION_ERRORS as error:
            handled: Exception = error
            if isinstance(error, ExceptionGroup):
                group = cast(ExceptionGroup[Exception], error)
                # The MCP client's task group can nest connection failures.
                # Leave failures with unrelated causes intact rather than
                # retrying a request whose failure was not purely transport.
                _, other = group.split(_TRANSPORT_ERRORS)
                if other is not None:
                    raise
                handled = group
            _LOG.warning(
                "kiwi_flight_search_failed",
                extra={
                    "route": f"{query.origin}-{query.destination}",
                    "error": type(handled).__name__,
                },
            )
            if delay == 0:
                raise FlightSearchError("Kiwi.com flight search could not be reached.") from error
            await asyncio.sleep(delay)
        except McpError as error:
            _LOG.warning(
                "kiwi_flight_search_refused",
                extra={"route": f"{query.origin}-{query.destination}", "code": error.error.code},
            )
            raise FlightSearchError("Kiwi.com refused the flight search.") from error
        except httpx.HTTPStatusError as error:
            _LOG.warning(
                "kiwi_flight_search_http_refused",
                extra={
                    "route": f"{query.origin}-{query.destination}",
                    "status": error.response.status_code,
                },
            )
            raise FlightSearchError(
                "Kiwi.com refused the HTTP request for flight search."
            ) from error
    raise AssertionError("the final flight request either returned or raised")
