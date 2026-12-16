"""The plain fetch behind ``web_fetch``: one GET per hop, no browser, public addresses only.

Every hop is checked before a byte is sent, and the connection goes to the
address that was checked, never to a name a resolver could answer again: the
name is resolved once per hop, every answer has to be public (see
:mod:`maxd.net.addresses`), and the request is then made to that address with
the page's own ``Host`` header and its own name for TLS, so the certificate
is still verified for the name the owner asked for. A resolver that changes
its answer between the check and the connect therefore reaches nothing.

By rule, before any lookup: ``localhost``, a single-label name, a name under
``.local``, ``.internal``, ``.home.arpa`` or ``.localhost``, a name with a
zone id and a name with a trailing dot are refused. An internationalised name
is converted once to its ASCII form, which is then the name the rules, the
lookup, ``Host`` and TLS all use. A redirect that leaves http(s) or drops
https for http is refused.

The order of the rules is the order of what is known: the address's own shape,
then the named local rules and the literal address check, then the lookup, and
the port last. So the local network and this Mac always get the one refusal
text, whatever port they name, and the hint to use the browser appears only
for a host that resolved to public addresses.

``allow_hosts`` exists for the tests: a local HTTP server is reachable only
if the fixture names its host, and no product code passes a host at all. A
named host skips the port rule too, so a fixture server on a free port works.

A refusal never says why: the model asked for one address and learns only
that it is not public, never whether a guessed name exists on this network.
The reason goes to the log, as fields, without the query string or the page.

The body is read raw and decoded here (see :mod:`maxd.net.bodies`): one gzip
or deflate layer at most, each chunk bounded by the room left under the cap,
so a nested or single-layer bomb is refused or cut rather than expanded.
"""

import asyncio
import logging
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx

from maxd.net.addresses import (
    ascii_host,
    host_name_problem,
    host_problem,
    public_address_problem,
)
from maxd.net.bodies import BodyDecoder, BodyEncodingError

TIMEOUT_SECONDS = 15.0
#: The whole call, all hops and the wait for the body together.
TOTAL_TIMEOUT_SECONDS = 30.0
MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
_RESOLVE_SECONDS = 5.0
_REDIRECT_STATUS: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}
#: What every refused address answers. One text, so a guessed name hides.
REFUSED_TEXT = "This is not a public web address."
#: What this fetch decodes; the page may answer with one of them or with nothing.
ACCEPTED_ENCODINGS = "gzip, deflate"
#: What a body this fetch will not decode answers. One text, no cause for the page to learn.
_BODY_TEXT = "That address answered with a body this fetch cannot read."
_HEADERS: dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Max/1.0",
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "application/pdf;q=0.8,text/plain;q=0.7,*/*;q=0.5"
    ),
    "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
    "Accept-Encoding": ACCEPTED_ENCODINGS,
}
_LOG = logging.getLogger(__name__)


type FetchErrorKind = Literal["timeout", "network", "other"]


class FetchError(Exception):
    """A fetch that was refused or that failed; the text is the owner's answer."""

    def __init__(self, message: str, kind: FetchErrorKind = "other") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True, slots=True)
class FetchLimits:
    """How long one hop and one whole fetch may take, and how much it may read."""

    timeout_seconds: float
    total_timeout_seconds: float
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


@dataclass(frozen=True, slots=True)
class _Target:
    """One hop: the page's own name and path, and the checked address to connect."""

    scheme: str
    host: str
    port: int
    path: str
    address: str


def _media_type(value: str) -> tuple[str, str | None]:
    """Media type and charset of a ``Content-Type`` header."""
    media_type, _, parameters = value.partition(";")
    charset: str | None = None
    for parameter in parameters.split(";"):
        name, _, setting = parameter.partition("=")
        if name.strip().lower() == "charset" and setting.strip():
            charset = setting.strip().strip("\"'")
    return media_type.strip().lower(), charset


def _target(url: str) -> _Target:
    """The hop ``url`` names, refused unless it is an http(s) address with no credentials."""
    try:
        split = urlsplit(url)
        port: int | None = split.port
    except ValueError as error:
        raise FetchError("That address is not a valid URL.") from error
    if split.scheme not in _SCHEMES:
        raise FetchError("This address is not http or https.")
    if not split.hostname:
        raise FetchError("That address names no host.")
    if split.username is not None or split.password is not None:
        raise FetchError("This address carries a password, so it was not read.")
    path: str = split.path or "/"
    if split.query:
        path = f"{path}?{split.query}"
    try:
        host: str = ascii_host(split.hostname)
    except UnicodeError as error:
        raise FetchError("That address is not a valid URL.") from error
    return _Target(split.scheme, host, port or _DEFAULT_PORTS[split.scheme], path, "")


async def _lookup(host: str, port: int) -> tuple[str, ...] | None:
    """Every address ``host`` answers with, or ``None`` when the lookup fails."""
    try:
        async with asyncio.timeout(_RESOLVE_SECONDS):
            infos = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
    except (socket.gaierror, UnicodeError, TimeoutError):
        return None
    return tuple(dict.fromkeys(str(info[4][0]) for info in infos))


async def resolve_public_address(host: str, port: int) -> tuple[str | None, str]:
    """One address to connect for ``host`` and the reason it has none.

    Public, so a caller that streams a body to disk (task 273) checks, and
    connects to, the same answer this fetch does.
    """
    addresses: tuple[str, ...] | None = await _lookup(host, port)
    if addresses is None:
        return None, "the lookup failed"
    if not addresses:
        return None, "resolves to no address"
    for address in addresses:
        problem: str | None = public_address_problem(address)
        if problem is not None:
            return None, f"answers {address}, which {problem}"
    return addresses[0], ""


def _refuse(host: str, reason: str) -> FetchError:
    """The one refusal, with the reason kept for the log and not for the model."""
    _LOG.warning("web_fetch_address_refused", extra={"host": host, "reason": reason})
    return FetchError(REFUSED_TEXT, "network")


def _request_url(target: _Target) -> str:
    """The address the socket connects to: the checked one, never the name."""
    host: str = f"[{target.address}]" if ":" in target.address else target.address
    port: str = "" if target.port == _DEFAULT_PORTS[target.scheme] else f":{target.port}"
    return f"{target.scheme}://{host}{port}{target.path}"


def _host_header(target: _Target) -> str:
    """The ``Host`` header: the page's own name, so a virtual host answers its page."""
    port: str = "" if target.port == _DEFAULT_PORTS[target.scheme] else f":{target.port}"
    return f"{target.host}{port}"


def _next_url(current: str, location: str) -> str:
    """Where ``location`` sends ``current``, refused when that leaves http(s) or drops https."""
    try:
        following: str = urljoin(current, location)
        before: str = urlsplit(current).scheme
        after: str = urlsplit(following).scheme
    except ValueError as error:
        raise FetchError("That address redirects to something that is not a URL.") from error
    if after not in _SCHEMES:
        raise FetchError("That address redirects to something this fetch cannot read.")
    if before == "https" and after == "http":
        raise FetchError("That address redirects from https to http, so it was not read.")
    return following


#: Asked before every hop, the first address and each redirect alike:
#: whether this address may be fetched at all (task 626 review, the
#: permission gate behind a card picture). ``False`` refuses the hop
#: before any byte is sent, so a redirect cannot reach a host the
#: caller never approved.
type FetchAuthorizer = Callable[[str], Awaitable[bool]]


class WebFetcher:
    """GETs one address and follows its redirects, each hop checked first."""

    def __init__(self, allow_hosts: frozenset[str], limits: FetchLimits) -> None:
        self._allow_hosts = allow_hosts
        self._limits = limits

    async def get(self, url: str, authorize: FetchAuthorizer | None = None) -> Fetched:
        """The document at ``url``, its redirects followed and checked."""
        try:
            async with asyncio.timeout(self._limits.total_timeout_seconds):
                return await self._follow(url, authorize)
        except TimeoutError as error:
            raise FetchError(
                "Reading that address took longer than "
                f"{self._limits.total_timeout_seconds:g} seconds, so it was not read.",
                "timeout",
            ) from error

    async def _follow(self, url: str, authorize: FetchAuthorizer | None = None) -> Fetched:
        """The hops from ``url``, each one checked before its request."""
        redirects: list[str] = []
        current: str = url
        for _ in range(self._limits.max_redirects + 1):
            if authorize is not None and not await authorize(current):
                raise FetchError("That address was not fetched.")
            target: _Target = await self._approved(current)
            status, location, media_type, charset, body, truncated = await self._once(target)
            if location is None:
                return Fetched(
                    current, status, media_type, charset, body, truncated, tuple(redirects)
                )
            redirects.append(current)
            current = _next_url(current, location)
        raise FetchError(
            "That address redirects more than "
            f"{self._limits.max_redirects} times, so it was not read."
        )

    async def _approved(self, url: str) -> _Target:
        """The hop to connect for ``url``, with the address every answer was checked against."""
        target: _Target = _target(url)
        if target.host in self._allow_hosts:
            return replace(target, address=target.host)
        rule: str | None = host_name_problem(target.host) or host_problem(target.host)
        if rule is not None:
            raise _refuse(target.host, rule)
        address, reason = await resolve_public_address(target.host, target.port)
        if address is None:
            raise _refuse(target.host, reason)
        if target.port != _DEFAULT_PORTS[target.scheme]:
            raise FetchError(
                f"Only the usual port of {target.scheme} "
                f"({_DEFAULT_PORTS[target.scheme]}) is read; use the browser for that address."
            )
        return replace(target, address=address)

    async def _once(self, target: _Target) -> tuple[int, str | None, str, str | None, bytes, bool]:
        """One hop: status, redirect target, media type, charset, body and whether more followed."""
        timeout = httpx.Timeout(self._limits.timeout_seconds)
        try:
            async with asyncio.timeout(self._limits.timeout_seconds):
                async with (
                    httpx.AsyncClient(
                        timeout=timeout, follow_redirects=False, trust_env=False
                    ) as client,
                    client.stream(
                        "GET",
                        _request_url(target),
                        headers={**_HEADERS, "Host": _host_header(target)},
                        extensions=_tls_name(target),
                    ) as response,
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
                f"That address did not answer within {self._limits.timeout_seconds:g} seconds.",
                "timeout",
            ) from error
        except httpx.HTTPError as error:
            kind: FetchErrorKind = (
                "timeout" if isinstance(error, httpx.TimeoutException) else "network"
            )
            raise FetchError(
                f"That address could not be read ({type(error).__name__}).", kind
            ) from error

    async def _read(self, response: httpx.Response) -> tuple[bytes, bool]:
        """The decoded body up to the size limit, and whether more would have followed."""
        try:
            decoder = BodyDecoder(response.headers.get("content-encoding"))
        except BodyEncodingError as error:
            raise FetchError(_BODY_TEXT) from error
        chunks: list[bytes] = []
        size: int = 0
        try:
            async for piece in response.aiter_raw():
                maximum: int = self._limits.max_bytes - size + 1
                decoded: bytes = await asyncio.to_thread(decoder.decode, piece, maximum)
                chunks.append(decoded)
                size += len(decoded)
                if size > self._limits.max_bytes:
                    return b"".join(chunks)[: self._limits.max_bytes], True
            tail: bytes = await asyncio.to_thread(decoder.finish)
        except BodyEncodingError as error:
            raise FetchError(_BODY_TEXT) from error
        chunks.append(tail)
        size += len(tail)
        if size > self._limits.max_bytes:
            return b"".join(chunks)[: self._limits.max_bytes], True
        return b"".join(chunks), False


def _tls_name(target: _Target) -> dict[str, str]:
    """The name TLS verifies, which is the page's own and never the checked address."""
    if target.scheme != "https":
        return {}
    return {"sni_hostname": target.host}
