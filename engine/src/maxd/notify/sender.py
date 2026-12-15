"""The HTTP/2 sender for Apple's push service; it logs the status and reason only."""

import importlib.util
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol, cast

import httpx

from maxd.json_types import JsonObject
from maxd.notify.token import ProviderToken, TokenKeyError
from maxd.settings import PushEnvironment

logger = logging.getLogger(__name__)

#: What one delivery attempt ended as.
Delivery = Literal["sent", "unregistered", "failed"]

SANDBOX_URL = "https://api.sandbox.push.apple.com"
PRODUCTION_URL = "https://api.push.apple.com"
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (0.5, 1.5)
_REQUEST_TIMEOUT_SECONDS = 10.0
#: Apple's reasons that mean "sign a fresh provider token and try once more".
TOKEN_REASONS = ("ExpiredProviderToken", "InvalidProviderToken")


def http2_available() -> bool:
    """True when this process can speak HTTP/2, which Apple's push service requires.

    httpx needs the ``h2`` package for it; pyproject lists the ``http2``
    extra, so an installed engine answers True.
    """
    return importlib.util.find_spec("h2") is not None


def base_url(environment: PushEnvironment) -> str:
    """The host that serves one device's build: sandbox or production."""
    return PRODUCTION_URL if environment == "production" else SANDBOX_URL


@dataclass(frozen=True, slots=True)
class PushOptions:
    """The per-notification headers Apple reads: when it expires and how it collapses."""

    expiration: int | None
    collapse_id: str | None


class PushSender(Protocol):
    """One way to reach a device; tests replace this with a fake."""

    async def send(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> Delivery: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class ApnsConfig:
    """Everything a delivery needs except the key, the device and its environment."""

    key_id: str
    team_id: str
    topic: str


class ApnsSender:
    """Send one payload to one device over Apple's HTTP/2 API."""

    def __init__(
        self,
        config: ApnsConfig,
        token: ProviderToken,
        transport: httpx.AsyncBaseTransport | None,
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._config = config
        self._token = token
        self._transport = transport
        self._sleep = sleep
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _client(self, environment: PushEnvironment) -> httpx.AsyncClient:
        host = base_url(environment)
        client = self._clients.get(host)
        if client is None:
            client = httpx.AsyncClient(
                # Apple needs HTTP/2; a test transport is plain HTTP/1.1.
                http2=self._transport is None,
                timeout=_REQUEST_TIMEOUT_SECONDS,
                trust_env=False,
                transport=self._transport,
            )
            self._clients[host] = client
        return client

    async def aclose(self) -> None:
        """Close every kept client; the engine calls this on shutdown."""
        clients = tuple(self._clients.values())
        self._clients.clear()
        for client in clients:
            await client.aclose()

    async def send(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> Delivery:
        """Deliver one payload, retrying 429 and 5xx, and report what happened."""
        client = self._client(environment)
        url = f"{base_url(environment)}/3/device/{device_token}"
        refresh = False
        free_retry = False
        for attempt in range(MAX_ATTEMPTS):
            if attempt and not free_retry:
                await self._sleep(BACKOFF_SECONDS[attempt - 1])
            free_retry = False
            try:
                response = await client.post(url, json=payload, headers=self._headers(options))
            except TokenKeyError as error:
                # A key that cannot sign never improves by trying again.
                logger.error(
                    "push_send_failed",
                    extra={"attempt": attempt + 1, "error": type(error).__name__},
                )
                return "failed"
            except httpx.HTTPError as error:
                # The error type only: a URL with the device token never lands here.
                logger.warning(
                    "push_send_failed",
                    extra={"attempt": attempt + 1, "error": type(error).__name__},
                )
                continue
            if response.status_code == 200:
                return "sent"
            reason = _reason(response)
            if response.status_code == 410:
                logger.info("push_unregistered", extra={"reason": reason})
                return "unregistered"
            logger.warning(
                "push_rejected",
                extra={
                    "status": response.status_code,
                    "reason": reason,
                    "attempt": attempt + 1,
                },
            )
            if response.status_code == 403 and reason in TOKEN_REASONS and not refresh:
                # Apple rejected the provider token itself: sign again, then retry once.
                refresh = True
                free_retry = True
                self._token.invalidate()
                continue
            if response.status_code == 429 or response.status_code >= 500:
                continue
            return "failed"
        logger.error("push_failed", extra={"attempts": MAX_ATTEMPTS})
        return "failed"

    async def send_strict(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> tuple[Literal["accepted", "failed", "unknown"], int | None]:
        """Daily ideas never retry after an uncertain delivery."""
        url = f"{base_url(environment)}/3/device/{device_token}"
        try:
            response = await self._client(environment).post(
                url, json=payload, headers=self._headers(options)
            )
        except TokenKeyError:
            return "failed", None
        except httpx.HTTPError:
            return "unknown", None
        return ("accepted" if response.status_code == 200 else "failed"), response.status_code

    def _headers(self, options: PushOptions) -> dict[str, str]:
        headers = {
            "authorization": f"bearer {self._token.token()}",
            "apns-topic": self._config.topic,
            "apns-push-type": "alert",
            "apns-priority": "10",
        }
        if options.expiration is not None:
            headers["apns-expiration"] = str(options.expiration)
        if options.collapse_id is not None:
            headers["apns-collapse-id"] = options.collapse_id
        return headers


def _reason(response: httpx.Response) -> str:
    """APNs names one machine reason; nothing else from the body is read."""
    try:
        body: object = response.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        reason = cast("dict[str, object]", body).get("reason")
        if isinstance(reason, str):
            return reason
    return ""
