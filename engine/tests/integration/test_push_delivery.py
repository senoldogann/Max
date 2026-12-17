"""The APNs sender against a fake peer: hosts, headers, 403, 410, 429, 5xx and logs."""

import asyncio
import json
import logging
from collections.abc import Callable
from typing import cast
from uuid import UUID

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from maxd.json_types import JsonObject
from maxd.notify.sender import (
    BACKOFF_SECONDS,
    MAX_ATTEMPTS,
    ApnsConfig,
    ApnsSender,
    PushOptions,
)
from maxd.notify.token import MIN_REFRESH_SECONDS, ProviderToken
from maxd.settings import PushEnvironment

_DEVICE = "ab" * 32
_PAYLOAD: JsonObject = {"aps": {"alert": {"title": "hi", "body": "there"}}}
_PLAIN = PushOptions(None, None)
_LIVE = PushOptions(None, None, push_type="liveactivity")
_APPROVAL = PushOptions(1765350000, "approval-1")
_BACKGROUND = PushOptions(1765350000, "conv-1", push_type="background", priority=5)

_Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(name="key_pem")
def fixture_key_pem() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")


def _sender(handler: _Handler, key_pem: str, sleeps: list[float], clock: list[float]) -> ApnsSender:
    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    config = ApnsConfig(key_id="KEY1234567", team_id="TEAM123456", topic="com.max.app")
    token = ProviderToken(config.key_id, config.team_id, key_pem, lambda: clock[0])
    return ApnsSender(config, token, httpx.MockTransport(handler), sleep)


def _send(sender: ApnsSender, environment: PushEnvironment, options: PushOptions) -> str:
    async def scenario() -> str:
        return await sender.send(_DEVICE, environment, options, _PAYLOAD)

    return asyncio.run(scenario())


def test_a_200_is_sent_with_the_apns_headers(key_pem: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    sleeps: list[float] = []
    assert _send(_sender(handler, key_pem, sleeps, [1000.0]), "sandbox", _PLAIN) == "sent"
    [request] = seen
    assert (request.url.host, request.url.path) == (
        "api.sandbox.push.apple.com",
        f"/3/device/{_DEVICE}",
    )
    assert request.headers["apns-topic"] == "com.max.app"
    assert request.headers["apns-push-type"] == "alert"
    assert request.headers["apns-priority"] == "10"
    assert request.headers["authorization"].startswith("bearer ")
    assert "apns-expiration" not in request.headers
    assert "apns-collapse-id" not in request.headers
    assert sleeps == []


def test_a_sent_alert_carries_a_push_id_and_logs_the_apns_id(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"apns-id": request.headers["apns-id"]})

    payload: JsonObject = {**_PAYLOAD, "kind": "run_finished"}

    async def scenario() -> str:
        sender = _sender(handler, key_pem, [], [1000.0])
        try:
            return await sender.send(_DEVICE, "sandbox", _PLAIN, payload)
        finally:
            await sender.aclose()

    with caplog.at_level(logging.INFO):
        assert asyncio.run(scenario()) == "sent"
    [request] = seen
    apns_id = request.headers["apns-id"]
    UUID(apns_id)
    body = json.loads(request.content)
    assert body["push_id"] == apns_id
    assert body["kind"] == "run_finished"
    [record] = [record for record in caplog.records if record.msg == "push_sent"]
    fields = cast("dict[str, object]", vars(record))
    assert fields["apns_id"] == apns_id
    assert fields["kind"] == "run_finished"
    assert fields["push_type"] == "alert"
    assert _DEVICE not in str(fields) and _DEVICE not in record.getMessage()


def test_the_strict_sender_logs_push_sent_for_a_daily_ideas_alert(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"apns-id": request.headers["apns-id"]})

    async def scenario() -> tuple[str, int | None]:
        sender = _sender(handler, key_pem, [], [1000.0])
        try:
            return await sender.send_strict(
                _DEVICE, "sandbox", _PLAIN, {**_PAYLOAD, "kind": "daily_ideas"}
            )
        finally:
            await sender.aclose()

    with caplog.at_level(logging.INFO):
        assert asyncio.run(scenario()) == ("accepted", 200)
    [request] = seen
    apns_id = request.headers["apns-id"]
    assert json.loads(request.content)["push_id"] == apns_id
    [record] = [record for record in caplog.records if record.msg == "push_sent"]
    assert cast("dict[str, object]", vars(record))["apns_id"] == apns_id


def test_each_device_reaches_the_host_of_its_own_environment(key_pem: str) -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200)

    sender = _sender(handler, key_pem, [], [1000.0])
    assert _send(sender, "sandbox", _PLAIN) == "sent"
    assert _send(sender, "production", _PLAIN) == "sent"
    assert hosts == ["api.sandbox.push.apple.com", "api.push.apple.com"]


def test_an_approval_push_carries_its_expiry_and_its_collapse_id(key_pem: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _APPROVAL) == "sent"
    [request] = seen
    assert request.headers["apns-expiration"] == "1765350000"
    assert request.headers["apns-collapse-id"] == "approval-1"


def test_a_410_reports_the_device_as_unregistered(key_pem: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(410, json={"reason": "Unregistered"})

    assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _PLAIN) == "unregistered"


def test_a_429_is_retried_after_a_backoff(key_pem: str) -> None:
    replies = [429, 429, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(replies.pop(0))

    sleeps: list[float] = []
    assert _send(_sender(handler, key_pem, sleeps, [1000.0]), "sandbox", _PLAIN) == "sent"
    assert sleeps == list(BACKOFF_SECONDS)


def test_a_5xx_that_never_recovers_logs_an_error_at_the_end(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503, json={"reason": "ServiceUnavailable"})

    sleeps: list[float] = []
    with caplog.at_level(logging.ERROR):
        assert _send(_sender(handler, key_pem, sleeps, [1000.0]), "sandbox", _PLAIN) == "failed"
    assert len(calls) == MAX_ATTEMPTS
    assert sleeps == list(BACKOFF_SECONDS)
    [record] = [record for record in caplog.records if record.msg == "push_failed"]
    assert record.levelno == logging.ERROR
    assert _DEVICE not in caplog.text


def test_a_hard_rejection_is_not_retried(key_pem: str) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(400, json={"reason": "BadCollapseId"})

    assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _PLAIN) == "failed"
    assert len(calls) == 1


def test_an_expired_provider_token_is_signed_again_and_retried_once(key_pem: str) -> None:
    seen: list[httpx.Request] = []
    clock = [1000.0]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            clock[0] += MIN_REFRESH_SECONDS
            return httpx.Response(403, json={"reason": "ExpiredProviderToken"})
        return httpx.Response(200)

    sleeps: list[float] = []
    sender = _sender(handler, key_pem, sleeps, clock)
    assert _send(sender, "sandbox", _PLAIN) == "sent"
    assert len(seen) == 2
    assert seen[0].headers["authorization"] != seen[1].headers["authorization"]
    assert sleeps == []


def test_a_fresh_token_is_not_refreshed_again_inside_twenty_minutes(key_pem: str) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(403, json={"reason": "InvalidProviderToken"})

    assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _PLAIN) == "failed"
    assert len(calls) == 2


def test_a_key_that_cannot_sign_is_not_retried(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    with caplog.at_level(logging.ERROR):
        assert _send(_sender(handler, "not a key", [], [1000.0]), "sandbox", _PLAIN) == "failed"
    assert calls == []
    assert [record.msg for record in caplog.records] == ["push_send_failed"]


def test_a_network_error_is_retried_without_logging_the_device(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    sleeps: list[float] = []
    with caplog.at_level(logging.WARNING):
        assert _send(_sender(handler, key_pem, sleeps, [1000.0]), "sandbox", _PLAIN) == "failed"
    assert sleeps == list(BACKOFF_SECONDS)
    assert len([record for record in caplog.records if record.msg == "push_send_failed"]) == 3
    assert _DEVICE not in caplog.text
    assert key_pem.splitlines()[1][:20] not in caplog.text


def test_a_rejection_logs_the_status_and_reason_without_secrets(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"reason": "BadCollapseId"})

    with caplog.at_level(logging.WARNING):
        assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _PLAIN) == "failed"
    [record] = [record for record in caplog.records if record.msg == "push_rejected"]
    fields = cast("dict[str, object]", vars(record))
    assert fields["status"] == 400
    assert fields["reason"] == "BadCollapseId"
    assert _DEVICE not in caplog.text
    assert key_pem.splitlines()[1][:20] not in caplog.text


def test_a_background_push_uses_the_background_type_at_priority_5(key_pem: str) -> None:
    """Task 407: Apple throttles silent pushes; priority 5 is their kind."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _BACKGROUND) == "sent"
    [request] = seen
    assert request.headers["apns-push-type"] == "background"
    assert request.headers["apns-priority"] == "5"
    assert request.headers["apns-collapse-id"] == "conv-1"
    assert request.headers["apns-topic"] == "com.max.app"


def test_a_live_activity_push_uses_its_own_topic_and_priority(key_pem: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    options = PushOptions(None, None, push_type="liveactivity", priority=5)
    assert _send(_sender(handler, key_pem, [], [1000.0]), "production", options) == "sent"
    [request] = seen
    assert request.headers["apns-topic"] == "com.max.app.push-type.liveactivity"
    assert request.headers["apns-push-type"] == "liveactivity"
    assert request.headers["apns-priority"] == "5"


@pytest.mark.parametrize(
    ("options", "status", "reason", "expected"),
    [
        (_PLAIN, 400, "BadDeviceToken", "unregistered"),
        (_PLAIN, 400, "Unregistered", "unregistered"),
        (_PLAIN, 410, "Unregistered", "unregistered"),
        (_LIVE, 400, "DeviceTokenNotForTopic", "unregistered"),
        # A gone reason on any other status is not Apple's pairing: the
        # token is kept, not forgotten on a stray reason string.
        (_PLAIN, 403, "BadDeviceToken", "failed"),
        (_LIVE, 403, "DeviceTokenNotForTopic", "failed"),
    ],
)
def test_a_token_apple_calls_gone_is_unregistered_without_a_retry(
    key_pem: str, options: PushOptions, status: int, reason: str, expected: str
) -> None:
    # The token is of no use any more (app removed or wrong environment),
    # so the caller forgets it instead of retrying forever.
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, json={"reason": reason})

    assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", options) == expected
    assert len(calls) == 1


def test_an_alert_token_of_another_topic_is_kept_and_warned(
    key_pem: str, caplog: pytest.LogCaptureFixture
) -> None:
    # DeviceTokenNotForTopic on an alert names a topic mix-up, not a dead
    # token: forgetting it would silence a working phone. Only a Live
    # Activity token, whose topic is derived, counts as gone this way.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"reason": "DeviceTokenNotForTopic"})

    with caplog.at_level(logging.WARNING):
        assert _send(_sender(handler, key_pem, [], [1000.0]), "sandbox", _PLAIN) == "failed"
    [record] = [record for record in caplog.records if record.msg == "push_rejected"]
    assert record.levelno == logging.WARNING
    assert cast("dict[str, object]", vars(record))["reason"] == "DeviceTokenNotForTopic"


def test_strict_sender_does_not_retry_an_ambiguous_read(key_pem: str) -> None:
    """Task 211: a timeout after posting must not duplicate a daily idea alert."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        raise httpx.ReadTimeout("fake APNs response lost", request=request)

    async def run() -> None:
        sender = _sender(handler, key_pem, [], [1000.0])
        try:
            assert await sender.send_strict(_DEVICE, "sandbox", _PLAIN, _PAYLOAD) == (
                "unknown",
                None,
            )
            assert len(seen) == 1
        finally:
            await sender.aclose()

    asyncio.run(run())
