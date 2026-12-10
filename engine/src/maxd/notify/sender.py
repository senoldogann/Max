"""The HTTP/2 sender for Apple's push service; it logs the status and reason only."""

import importlib.util
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol, cast

import httpx

from maxd.json_types import JsonObject
from maxd.notify.token import ProviderToken, TokenKeyError

logger = logging.getLogger(__name__)

#: What one delivery attempt ended as.
Delivery = Literal["sent", "unregistered", "failed"]

SANDBOX_URL = "https://api.sandbox.push.apple.com"
PRODUCTION_URL = "https://api.push.apple.com"
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (0.5, 1.5)
_REQUEST_TIMEOUT_SECONDS = 10.0


def http2_available() -> bool:
    """True when httpx can speak HTTP/2, which Apple's push service requires.

    The ``h2`` package is what httpx needs; pyproject does not list it yet, so
    pushes stay off until it is declared and installed.
    """
    return importlib.util.find_spec("h2") is not None


class PushSender(Protocol):
    """One way to reach a device; tests replace this with a fake."""

    async def send(self, device_token: str, payload: JsonObject) -> Delivery: ...


@dataclass(frozen=True, slots=True)
class ApnsConfig:
    """Everything a delivery needs except the key and the device token."""

    key_id: str
    team_id: str
    topic: str
    production: bool

    @property
    def base_url(self) -> str:
        return PRODUCTION_URL if self.production else SANDBOX_URL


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

    async def send(self, device_token: str, payload: JsonObject) -> Delivery:
        """Deliver one payload, retrying 429 and 5xx, and report what happened."""
        async with httpx.AsyncClient(
            # Apple needs HTTP/2; a test transport is plain HTTP/1.1.
            http2=self._transport is None,
            timeout=_REQUEST_TIMEOUT_SECONDS,
            trust_env=False,
            transport=self._transport,
        ) as client:
            for attempt in range(MAX_ATTEMPTS):
                if attempt:
                    await self._sleep(BACKOFF_SECONDS[attempt - 1])
                try:
                    response = await client.post(
                        f"{self._config.base_url}/3/device/{device_token}",
                        json=payload,
                        headers=self._headers(),
                    )
                except (httpx.HTTPError, TokenKeyError) as error:
                    # The error type only: a URL with the device token or the key never lands here.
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
                if response.status_code == 429 or response.status_code >= 500:
                    continue
                return "failed"
        return "failed"

    def _headers(self) -> dict[str, str]:
        return {
            "authorization": f"bearer {self._token.token()}",
            "apns-topic": self._config.topic,
            "apns-push-type": "alert",
            "apns-priority": "10",
        }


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
