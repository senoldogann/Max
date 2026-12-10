"""The APNs sender against a fake peer: 200, 410, 429, 5xx and logging."""

import asyncio
import logging
from collections.abc import Callable
from typing import cast

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from maxd.json_types import JsonObject
from maxd.notify.sender import BACKOFF_SECONDS, MAX_ATTEMPTS, ApnsConfig, ApnsSender
from maxd.notify.token import ProviderToken

_DEVICE = "ab" * 32
_PAYLOAD: JsonObject = {"aps": {"alert": {"title": "hi", "body": "there"}}}

_Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(name="key_pem")
def fixture_key_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")


def _sender(handler: _Handler, key_pem: str, sleeps: list[float], production: bool) -> ApnsSender:
    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    config = ApnsConfig(
        key_id="KEY1234567",
        team_id="TEAM123456",
        topic="com.max.app",
        production=production,
    )
    token = ProviderToken(config.key_id, config.team_id, key_pem, lambda: 1000.0)
    return ApnsSender(config, token, httpx.MockTransport(handler), sleep)


def _send(sender: ApnsSender) -> str:
    async def scenario() -> str:
        return await sender.send(_DEVICE, _PAYLOAD)

    return asyncio.run(scenario())


def test_a_200_is_sent_with_the_apns_headers(key_pem: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    sleeps: list[float] = []
    assert _send(_sender(handler, key_pem, sleeps, production=False)) == "sent"
    [request] = seen
    assert (request.url.host, request.url.path) == (
        "api.sandbox.push.apple.com",
        f"/3/device/{_DEVICE}",
    )
    assert request.headers["apns-topic"] == "com.max.app"
    assert request.headers["apns-push-type"] == "alert"
    assert request.headers["authorization"].startswith("bearer ")
    assert sleeps == []


def test_production_uses_the_production_host(key_pem: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    assert _send(_sender(handler, key_pem, [], production=True)) == "sent"
    assert seen[0].url.host == "api.push.apple.com"


def test_a_410_reports_the_device_as_unregistered(key_pem: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(410, json={"reason": "Unregistered"})

    assert _send(_sender(handler, key_pem, [], production=False)) == "unregistered"


def test_a_429_is_retried_after_a_backoff(key_pem: str) -> None:
    replies = [429, 429, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(replies.pop(0))

    sleeps: list[float] = []
    assert _send(_sender(handler, key_pem, sleeps, production=False)) == "sent"
    assert sleeps == list(BACKOFF_SECONDS)


def test_a_5xx_that_never_recovers_gives_up_after_the_last_attempt(key_pem: str) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503, json={"reason": "ServiceUnavailable"})

    sleeps: list[float] = []
    assert _send(_sender(handler, key_pem, sleeps, production=False)) == "failed"
    assert len(calls) == MAX_ATTEMPTS
    assert sleeps == list(BACKOFF_SECONDS)


def test_a_hard_rejection_is_not_retried(key_pem: str) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(400, json={"reason": "BadDeviceToken"})

    assert _send(_sender(handler, key_pem, [], production=False)) == "failed"
    assert len(calls) == 1


def test_a_network_error_is_retried_without_logging_the_device(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    sleeps: list[float] = []
    with caplog.at_level(logging.WARNING):
        assert _send(_sender(handler, key_pem, sleeps, production=False)) == "failed"
    assert sleeps == list(BACKOFF_SECONDS)
    assert len([record for record in caplog.records if record.msg == "push_send_failed"]) == 3
    assert _DEVICE not in caplog.text
    assert key_pem.splitlines()[1][:20] not in caplog.text


def test_a_rejection_logs_the_status_and_reason_without_secrets(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"reason": "BadDeviceToken"})

    with caplog.at_level(logging.WARNING):
        assert _send(_sender(handler, key_pem, [], production=False)) == "failed"
    [record] = [record for record in caplog.records if record.msg == "push_rejected"]
    fields = cast("dict[str, object]", vars(record))
    assert fields["status"] == 400
    assert fields["reason"] == "BadDeviceToken"
    assert _DEVICE not in caplog.text
    assert key_pem.splitlines()[1][:20] not in caplog.text
