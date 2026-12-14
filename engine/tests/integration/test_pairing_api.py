"""Owner confirmation and listener separation over real SQLite and HTTP routing."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI

from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.desktop.permissions import permission_report
from maxd.pairing.state import Pairing
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.device_proof import encode_base64url
from maxd.store.local_token import ensure_local_token
from support.waits import HANG_GUARD_SECONDS

_PAIR = "/v1/pairing"


class _Clock:
    def __init__(self) -> None:
        self.at = datetime.now(UTC)

    def now(self) -> datetime:
        return self.at

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _auth(token: str) -> dict[str, str]:
    return {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}


def _local(tmp_path: Path) -> tuple[FastAPI, dict[str, str]]:
    settings = Settings(data_dir=tmp_path, public_url="https://max.example.test:8443")
    application = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    return application, _auth(file.read_text().strip())


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local.test")


def test_exchange_is_one_time_and_needs_local_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "maxd.api.permissions.read_permissions",
        lambda: permission_report(True, False, "not_asked", "granted"),
    )
    local, auth = _local(tmp_path)
    tail = cast(FastAPI, local.state.tailnet_app)

    async def check() -> None:
        async with _client(local) as mac, _client(tail) as phone:
            issue = await mac.post(_PAIR, headers=auth)
            assert issue.status_code == 200 and issue.headers["cache-control"] == "no-store"
            assert issue.json()["url"] == "https://max.example.test:8443"
            assert (await phone.post(_PAIR, headers=auth)).status_code == 404
            body = {"code": issue.json()["code"], "device_name": " Cafe\u0301\u202e iPhone "}
            headers = {"Tailscale-User-Login": "owner@example.test"}
            first, second = await asyncio.gather(
                phone.post(f"{_PAIR}/exchange", json=body, headers=headers),
                mac.post(f"{_PAIR}/exchange", json=body, headers=headers),
            )
            assert sorted([first.status_code, second.status_code]) == [200, 400]
            winner = first if first.status_code == 200 else second
            key, token = winner.json()["device_id"], winner.json()["token"]
            assert winner.json()["status"] == "pending"
            pending = await phone.get("/v1/version", headers=_auth(token))
            assert pending.status_code == 403
            assert pending.json() == {"detail": "waiting for approval on your Mac"}
            rows = (await mac.get(f"{_PAIR}/pending", headers=auth)).json()
            assert rows[0]["name"] == "Café iPhone"
            expires = datetime.fromisoformat(rows[0]["expires_at"])
            assert expires.tzinfo is not None
            assert 115 <= (expires - datetime.now(UTC)).total_seconds() <= 120
            assert rows[0]["tailscale_login"] == ("owner@example.test" if winner is first else None)
            decision = f"{_PAIR}/pending/{key}/decision"
            assert (
                await phone.post(decision, headers=auth, json={"allow": True})
            ).status_code == 404
            assert (await mac.post(decision, headers=auth, json={"allow": True})).status_code == 204
            assert (await mac.post(decision, headers=auth, json={"allow": True})).status_code == 404
            assert (await phone.get("/v1/version", headers=_auth(token))).status_code == 200
            assert (await mac.post(_PAIR, headers=_auth(token))).status_code == 403
            for path in (f"{_PAIR}/pending", f"{_PAIR}/events"):
                assert (await mac.get(path, headers=_auth(token))).status_code == 403
                assert (await phone.get(path, headers=_auth(token))).status_code == 404
            blocked = await mac.post(decision, headers=_auth(token), json={"allow": True})
            assert blocked.status_code == 403
            assert (await phone.get("/v1/permissions", headers=_auth(token))).status_code == 200
            devices = (await phone.get("/v1/devices", headers=_auth(token))).json()
            assert [(d["kind"], d["current"]) for d in devices] == [
                ("local", False),
                ("paired", True),
            ]
            assert devices[1]["last_seen_at"] is not None
            assert (
                await phone.delete(f"/v1/devices/{devices[0]['id']}", headers=_auth(token))
            ).status_code == 403
            assert (
                await mac.delete(f"/v1/devices/{devices[0]['id']}", headers=auth)
            ).status_code == 409
            assert (
                await phone.delete(f"/v1/devices/{key}", headers=_auth(token))
            ).status_code == 204
            assert (await phone.get("/v1/version", headers=_auth(token))).status_code == 401

    asyncio.run(check())


def test_code_replacement_expiry_denial_and_silence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _Clock()
    monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
    app, auth = _local(tmp_path)

    async def check() -> None:
        async with app.router.lifespan_context(app), _client(app) as mac:

            async def issue() -> str:
                return cast(str, (await mac.post(_PAIR, headers=auth)).json()["code"])

            async def exchange(code: str, name: str = "Phone") -> httpx.Response:
                return await mac.post(f"{_PAIR}/exchange", json={"code": code, "device_name": name})

            first = await issue()
            replacement = await issue()
            assert (await exchange(first)).status_code == 400
            assert (await exchange(replacement, "\u202e\x00")).status_code == 422
            waiting = (await exchange(replacement)).json()
            response = await mac.post(
                f"{_PAIR}/pending/{waiting['device_id']}/decision",
                headers=auth,
                json={"allow": False},
            )
            assert response.status_code == 204
            assert (
                await mac.get("/v1/version", headers=_auth(waiting["token"]))
            ).status_code == 401

            expiring = await issue()
            clock.at += timedelta(minutes=5)
            assert (await exchange(expiring)).status_code == 400
            waiting = (await exchange(await issue())).json()
            clock.at += timedelta(seconds=120)
            assert (
                await mac.get("/v1/version", headers=_auth(waiting["token"]))
            ).status_code == 401
            decision = f"{_PAIR}/pending/{waiting['device_id']}/decision"
            assert (await mac.post(decision, headers=auth, json={"allow": True})).status_code == 404
            assert (await mac.get(f"{_PAIR}/pending", headers=auth)).json() == []

    asyncio.run(check())


def test_rate_limit_is_per_caller_not_per_code(tmp_path: Path) -> None:
    local, auth = _local(tmp_path)
    tail = cast(FastAPI, local.state.tailnet_app)

    async def check() -> None:
        async with _client(local) as mac, _client(tail) as phone:
            code = (await mac.post(_PAIR, headers=auth)).json()["code"]
            exchange = f"{_PAIR}/exchange"
            a = {"Tailscale-User-Login": "first@example.test"}
            for _ in range(8):
                bad = await phone.post(
                    exchange, headers=a, json={"code": "wrong", "device_name": "A"}
                )
                assert bad.status_code == 400
            body = {"code": code, "device_name": "B"}
            assert (await phone.post(exchange, headers=a, json=body)).status_code == 429
            b = {"Tailscale-User-Login": "second@example.test"}
            assert (await phone.post(exchange, headers=b, json=body)).status_code == 200

    asyncio.run(check())


def test_silence_reaps_a_pending_device_without_a_request(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()

    async def check() -> None:
        pairing = Pairing(store, lambda: datetime.now(UTC), confirm_seconds=0.03)
        try:
            code, _ = await pairing.issue()
            _, token = await pairing.exchange(code, "Phone", None, None)
            changed = pairing.changed
            if store.lookup(token) is not None:
                await asyncio.wait_for(changed.wait(), HANG_GUARD_SECONDS)
            assert store.lookup(token) is None
        finally:
            pairing.close()

    asyncio.run(check())


def test_exchange_counts_invalid_names_and_caps_streamed_bodies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _Clock()
    monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
    local, auth = _local(tmp_path)
    tail = cast(FastAPI, local.state.tailnet_app)

    async def oversized() -> AsyncIterator[bytes]:
        yield b" " * 2048
        yield b" " * 2049

    async def check() -> None:
        async with _client(local) as mac, _client(tail) as phone:
            code = (await mac.post(_PAIR, headers=auth)).json()["code"]
            exchange = f"{_PAIR}/exchange"
            a = {"Tailscale-User-Login": "first@example.test", "Content-Type": "application/json"}
            too_large = await phone.post(exchange, headers=a, content=oversized())
            assert too_large.status_code == 413
            assert code not in too_large.text
            malformed = await phone.post(exchange, headers=a, content=b"{")
            assert malformed.status_code == 422
            for _ in range(6):
                invalid = await phone.post(
                    exchange,
                    headers=a,
                    json={"code": code, "device_name": " "},
                )
                assert invalid.status_code == 422
                assert code not in invalid.text
            body = {"code": code, "device_name": "Phone"}
            assert (await phone.post(exchange, headers=a, json=body)).status_code == 429
            b = {"Tailscale-User-Login": "second@example.test"}
            assert (await phone.post(exchange, headers=b, json=body)).status_code == 200

    asyncio.run(check())


def test_short_pairing_timeouts_flow_through_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The test-mode overrides reach the live routes: a code and a pending
    device both expire on the configured seconds."""
    monkeypatch.setattr(
        "maxd.api.permissions.read_permissions",
        lambda: permission_report(True, False, "not_asked", "granted"),
    )
    settings = Settings(
        data_dir=tmp_path,
        test_mode=True,
        pairing_code_seconds=1.0,
        pairing_confirm_seconds=2.0,
        public_url="https://max.example.test:8443",
    )
    local = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    auth = _auth(file.read_text().strip())
    tail = cast(FastAPI, local.state.tailnet_app)

    async def check() -> None:
        async with _client(local) as mac, _client(tail) as phone:
            headers = {"Tailscale-User-Login": "owner@example.test"}
            stale = (await mac.post(_PAIR, headers=auth)).json()["code"]
            await asyncio.sleep(1.2)
            body = {"code": stale, "device_name": "Phone"}
            expired = await phone.post(f"{_PAIR}/exchange", json=body, headers=headers)
            assert expired.status_code == 400
            fresh = (await mac.post(_PAIR, headers=auth)).json()["code"]
            body = {"code": fresh, "device_name": "Phone"}
            exchanged = await phone.post(f"{_PAIR}/exchange", json=body, headers=headers)
            assert exchanged.status_code == 200
            device_id = exchanged.json()["device_id"]
            rows = (await mac.get(f"{_PAIR}/pending", headers=auth)).json()
            assert [row["id"] for row in rows] == [device_id]
            await asyncio.sleep(2.2)
            assert (await mac.get(f"{_PAIR}/pending", headers=auth)).json() == []
            decision = await mac.post(
                f"{_PAIR}/pending/{device_id}/decision", json={"allow": True}, headers=auth
            )
            assert decision.status_code == 404

    asyncio.run(check())


def test_any_active_device_can_rename_any_device(tmp_path: Path) -> None:
    local, auth = _local(tmp_path)
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    phone_token = store.create_device_token("iPhone")
    devices = store.list_active()
    phone = next(device for device in devices if device.kind == "paired")
    mac = next(device for device in devices if device.kind == "local")

    async def check() -> None:
        async with _client(local) as client:
            renamed = await client.patch(
                f"/v1/devices/{phone.id}",
                json={"name": "  Senol iPhone  "},
                headers=_auth(phone_token),
            )
            assert renamed.status_code == 204
            renamed_mac = await client.patch(
                f"/v1/devices/{mac.id}", json={"name": "Studio Mac"}, headers=auth
            )
            assert renamed_mac.status_code == 204
            rows = (await client.get("/v1/devices", headers=auth)).json()
            assert {row["id"]: row["name"] for row in rows} == {
                phone.id: "Senol iPhone",
                mac.id: "Studio Mac",
            }
            for bad in ("", "   ", "x" * 61):
                rejected = await client.patch(
                    f"/v1/devices/{phone.id}", json={"name": bad}, headers=auth
                )
                assert rejected.status_code == 422
            missing = await client.patch("/v1/devices/9999", json={"name": "Nobody"}, headers=auth)
            assert missing.status_code == 404

    asyncio.run(check())


def _proof_key() -> str:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return encode_base64url(der)


def test_pending_and_device_list_show_proof_key(tmp_path: Path) -> None:
    """The pending prompt and the device list say which devices hold a proof
    key, without ever sending the key itself."""
    local, auth = _local(tmp_path)
    tail = cast(FastAPI, local.state.tailnet_app)
    key_text = _proof_key()

    async def check() -> None:
        async with _client(local) as mac, _client(tail) as phone:

            async def exchange(name: str, proof: str | None) -> int:
                code = (await mac.post(_PAIR, headers=auth)).json()["code"]
                body: dict[str, str] = {"code": code, "device_name": name}
                if proof is not None:
                    body["proof_public_key"] = proof
                reply = await phone.post(
                    f"{_PAIR}/exchange",
                    json=body,
                    headers={"Tailscale-User-Login": "owner@example.test"},
                )
                assert reply.status_code == 200, reply.text
                return cast(int, reply.json()["device_id"])

            keyed = await exchange("Keyed Phone", key_text)
            plain = await exchange("Plain Phone", None)
            rows = (await mac.get(f"{_PAIR}/pending", headers=auth)).json()
            assert {row["name"]: row["proof_key"] for row in rows} == {
                "Keyed Phone": True,
                "Plain Phone": False,
            }
            assert key_text not in str(rows)
            for device_id in (keyed, plain):
                decision = await mac.post(
                    f"{_PAIR}/pending/{device_id}/decision",
                    headers=auth,
                    json={"allow": True},
                )
                assert decision.status_code == 204
            devices = (await mac.get("/v1/devices", headers=auth)).json()
            by_name = {d["name"]: d["proof_key"] for d in devices}
            assert by_name["Keyed Phone"] is True
            assert by_name["Plain Phone"] is False
            assert all(d["proof_key"] is False for d in devices if d["kind"] == "local")
            assert key_text not in str(devices)
            assert (await mac.delete(f"/v1/devices/{keyed}", headers=auth)).status_code == 204
            devices = (await mac.get("/v1/devices", headers=auth)).json()
            assert keyed not in {d["id"] for d in devices}
            assert all(d["proof_key"] is False for d in devices)

    asyncio.run(check())


def test_pairing_wait_and_unpair_wire_outcomes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 425: pin the existing engine replies the phone uses to reconcile a retry."""
    clock = _Clock()
    monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
    app, owner = _local(tmp_path)
    tail = cast(FastAPI, app.state.tailnet_app)

    async def check() -> None:
        async with _client(app) as mac, _client(tail) as phone:

            async def begin() -> tuple[int, dict[str, str]]:
                issued = await mac.post(_PAIR, headers=owner)
                assert issued.status_code == 200
                exchanged = await phone.post(
                    f"{_PAIR}/exchange",
                    json={"code": issued.json()["code"], "device_name": "Phone"},
                )
                assert exchanged.status_code == 200
                return exchanged.json()["device_id"], _auth(exchanged.json()["token"])

            def rejected(response: httpx.Response) -> None:
                assert response.status_code == 401
                assert response.headers["www-authenticate"] == "Bearer"
                assert response.json() == {"detail": "missing or invalid device token"}

            approved, credential = await begin()
            waiting = await phone.get("/v1/version", headers=credential)
            assert waiting.status_code == 403
            assert waiting.json() == {"detail": "waiting for approval on your Mac"}
            assert (
                await mac.post(
                    f"{_PAIR}/pending/{approved}/decision", headers=owner, json={"allow": True}
                )
            ).status_code == 204
            clock.at += timedelta(seconds=121)
            assert (await phone.get("/v1/version", headers=credential)).status_code == 200
            assert (
                await phone.delete(f"/v1/devices/{approved}", headers=credential)
            ).status_code == 204
            rejected(await phone.delete(f"/v1/devices/{approved}", headers=credential))

            denied, credential = await begin()
            assert (
                await mac.post(
                    f"{_PAIR}/pending/{denied}/decision", headers=owner, json={"allow": False}
                )
            ).status_code == 204
            rejected(await phone.delete(f"/v1/devices/{denied}", headers=credential))

            expired, credential = await begin()
            clock.at += timedelta(seconds=121)
            rejected(await phone.delete(f"/v1/devices/{expired}", headers=credential))

    asyncio.run(check())
