"""Where ``web_search`` gets its results: one adapter, no paid key (task 351).

``SearchBackend`` is the seam; ``DuckDuckGoLite`` is its one implementation.
It reads DuckDuckGo's lite page through :class:`maxd.net.fetch.WebFetcher`,
the same fetch ``web_fetch`` uses, so a search obeys the same network rules:
public http and https only, checked on every redirect, size and time
limits. A ``SearchError`` carries Max's own words only: never the server's
text, which reaches the model inside the fence or not at all.
"""

import asyncio
from typing import Literal, Protocol

from maxd.net.fetch import (
    MAX_BYTES,
    MAX_REDIRECTS,
    TIMEOUT_SECONDS,
    TOTAL_TIMEOUT_SECONDS,
    FetchError,
    FetchLimits,
    WebFetcher,
)
from maxd.web.documents import decode_body
from maxd.web.search import SearchHit, is_challenge, lite_search_url, parse_lite_results

type SearchErrorCode = Literal[
    "bot_check",
    "http_error",
    "timeout",
    "unreachable",
    "parse_error",
    "other",
]


class SearchError(Exception):
    """A search that gave no results; the message is Max's, safe to hand the model."""

    def __init__(self, message: str, code: SearchErrorCode = "other") -> None:
        super().__init__(message)
        self.code: SearchErrorCode = code


class SearchBackend(Protocol):
    def address(self, query: str) -> str:
        """The address a search for ``query`` reads; the approval card names its host."""
        ...

    async def search(self, query: str) -> tuple[SearchHit, ...]: ...


class DuckDuckGoLite:
    """DuckDuckGo's lite result page: plain HTML, no key, no JavaScript."""

    def __init__(self, fetcher: WebFetcher) -> None:
        self._fetcher = fetcher

    @classmethod
    def on_this_mac(cls) -> "DuckDuckGoLite":
        limits = FetchLimits(
            timeout_seconds=TIMEOUT_SECONDS,
            total_timeout_seconds=TOTAL_TIMEOUT_SECONDS,
            max_bytes=MAX_BYTES,
            max_redirects=MAX_REDIRECTS,
        )
        return cls(WebFetcher(frozenset(), limits))

    def address(self, query: str) -> str:
        return lite_search_url(query)

    async def search(self, query: str) -> tuple[SearchHit, ...]:
        try:
            fetched = await self._fetcher.get(self.address(query))
        except FetchError as error:
            code: SearchErrorCode = (
                "timeout"
                if error.kind == "timeout"
                else "unreachable"
                if error.kind == "network"
                else "other"
            )
            raise SearchError(f"The search engine could not be reached. {error}", code) from error
        if fetched.status != 200:
            code = "bot_check" if fetched.status == 202 else "http_error"
            raise SearchError(
                f"The search engine answered HTTP {fetched.status}, so there are no results.", code
            )
        page = decode_body(fetched.body, fetched.charset)
        if is_challenge(page):
            raise SearchError(
                "The search engine asked for a human check, so there are no results. "
                "Search in the browser instead.",
                "bot_check",
            )
        try:
            return await asyncio.to_thread(parse_lite_results, page)
        except Exception as error:
            raise SearchError(
                "The search engine answered with a page Max could not read.", "parse_error"
            ) from error
