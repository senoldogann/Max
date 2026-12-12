"""The plain fetch behind ``web_fetch``: one GET per hop, no browser, public addresses only.

Every hop is checked before a byte is sent: the host is resolved, and every
address it answers with has to be public (see :mod:`maxd.net.addresses`).
The connection then follows the name, so a resolver that changes its answer
between the check and the connect can still reach a private address; a
fetch that binds its socket to the checked address belongs with the shared
guard of task 273, and this fetch does not do it yet.

``allow_hosts`` exists for the tests: a local HTTP server is reachable only
if the fixture names its host, and no product code passes a host at all.
"""

import asyncio
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from maxd.net.addresses import host_problem, public_address_problem

TIMEOUT_SECONDS = 15.0
MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
_RESOLVE_SECONDS = 5.0
_REDIRECT_STATUS: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_HEADERS: dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Max/1.0",
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "application/pdf;q=0.8,text/plain;q=0.7,*/*;q=0.5"
    ),
    "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
}


class FetchError(Exception):
    """A fetch that was refused or that failed; the text is the owner's answer."""


@dataclass(frozen=True, slots=True)
class FetchLimits:
    """How long one fetch may take and how much it may read."""

    timeout_seconds: float
    max_bytes: int
    max_redirects: int


@dataclass(frozen=True, slots=True)
class Fetched:
    """One document from the web: where it ended up, its status and its body."""

    url: str
    status: int
    media_type: str
    charset: str | None
    body: bytes
    truncated: bool
    redirects: tuple[str, ...]


def _media_type(value: str) -> tuple[str, str | None]:
    """Media type and charset of a ``Content-Type`` header."""
    media_type, _, parameters = value.partition(";")
    charset: str | None = None
    for parameter in parameters.split(";"):
        name, _, setting = parameter.partition("=")
        if name.strip().lower() == "charset" and setting.strip():
            charset = setting.strip().strip("\"'")
    return media_type.strip().lower(), charset


def _host_port(url: str) -> tuple[str, int]:
    """Host and port of ``url``, refused unless it is an http(s) address with no credentials."""
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError as error:
        raise FetchError("That address is not a valid URL.") from error
    if split.scheme not in _SCHEMES:
        raise FetchError("web_fetch reads http and https addresses only.")
    if not split.hostname:
        raise FetchError("That address names no host.")
    if split.username is not None or split.password is not None:
        raise FetchError("web_fetch does not read addresses that carry a password.")
    return split.hostname, port or (443 if split.scheme == "https" else 80)


async def _address_problem(host: str, port: int) -> str | None:
    """Why ``host`` may not be reached, or ``None`` when every address it has is public."""
    literal: str | None = host_problem(host)
    if literal is not None:
        return literal
    try:
        async with asyncio.timeout(_RESOLVE_SECONDS):
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
    except (socket.gaierror, UnicodeError):
        return "does not resolve"
    except TimeoutError:
        return "took too long to resolve"
    addresses: tuple[str, ...] = tuple(dict.fromkeys(str(info[4][0]) for info in infos))
    if not addresses:
        return "resolves to no address"
    return next(
        (problem for address in addresses if (problem := public_address_problem(address))),
        None,
    )


class WebFetcher:
    """GETs one address and follows its redirects, each hop checked first."""

    def __init__(self, allow_hosts: frozenset[str], limits: FetchLimits) -> None:
        self._allow_hosts = allow_hosts
        self._limits = limits

    async def get(self, url: str) -> Fetched:
        """The document at ``url``, its redirects followed and checked."""
        redirects: list[str] = []
        current: str = url
        for _ in range(self._limits.max_redirects + 1):
            await self._check(current)
            status, location, media_type, charset, body, truncated = await self._once(current)
            if location is not None:
                redirects.append(current)
                current = urljoin(current, location)
                continue
            return Fetched(current, status, media_type, charset, body, truncated, tuple(redirects))
        raise FetchError(
            "That address redirects more than "
            f"{self._limits.max_redirects} times, so it was not read."
        )

    async def _check(self, url: str) -> None:
        host, port = _host_port(url)
        if host in self._allow_hosts:
            return
        problem: str | None = await _address_problem(host, port)
        if problem is not None:
            raise FetchError(
                f"{host} {problem}, so it was not read; web_fetch reads the public internet only."
            )

    async def _once(self, url: str) -> tuple[int, str | None, str, str | None, bytes, bool]:
        """One hop: status, redirect target, media type, charset, body and whether more followed."""
        timeout = httpx.Timeout(self._limits.timeout_seconds)
        try:
            async with asyncio.timeout(self._limits.timeout_seconds):
                async with (
                    httpx.AsyncClient(
                        timeout=timeout, follow_redirects=False, trust_env=False
                    ) as client,
                    client.stream("GET", url, headers=_HEADERS) as response,
                ):
                    media_type, charset = _media_type(response.headers.get("content-type", ""))
                    location: str | None = (
                        response.headers.get("location")
                        if response.status_code in _REDIRECT_STATUS
                        else None
                    )
                    if location is not None:
                        return response.status_code, location, media_type, charset, b"", False
                    body, truncated = await self._read(response)
                    return (
                        response.status_code,
                        None,
                        media_type,
                        charset,
                        body,
                        truncated,
                    )
        except TimeoutError as error:
            raise FetchError(
                f"That address did not answer within {self._limits.timeout_seconds:g} seconds."
            ) from error
        except httpx.HTTPError as error:
            raise FetchError(f"That address could not be read ({type(error).__name__}).") from error

    async def _read(self, response: httpx.Response) -> tuple[bytes, bool]:
        """The body up to the size limit, and whether more would have followed."""
        chunks: list[bytes] = []
        size: int = 0
        async for piece in response.aiter_bytes():
            chunks.append(piece)
            size += len(piece)
            if size > self._limits.max_bytes:
                return b"".join(chunks)[: self._limits.max_bytes], True
        return b"".join(chunks), False
