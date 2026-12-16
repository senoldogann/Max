"""Both real loopback listeners share device state; revocation stops both stream kinds."""

import asyncio
import json
import socket
from collections.abc import AsyncGenerator
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import cast

import httpx
import uvicorn
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.listeners import Listeners
from maxd.providers.base import TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.device_proof import encode_base64url
from maxd.store.local_token import ensure_local_token
from support.waits import HANG_GUARD_SECONDS


def _socket(stack: ExitStack) -> tuple[socket.socket, int]:
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    sock.bind(("127.0.0.1", 0))
    return sock, cast(tuple[str, int], sock.getsockname())[1]


@asynccontextmanager
async def _serve(app: FastAPI) -> AsyncGenerator[tuple[str, str]]:
    with ExitStack() as stack:
        mac, mac_port = _socket(stack)
        phone, phone_port = _socket(stack)
        surfaces = Listeners(app, cast(FastAPI, app.state.tailnet_app), phone_port)
        config = uvicorn.Config(
            surfaces, interface="asgi3", proxy_headers=False, log_level="warning"
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[mac, phone]))
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{mac_port}", f"http://127.0.0.1:{phone_port}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, HANG_GUARD_SECONDS)


async def _pair(mac: httpx.AsyncClient, phone: httpx.AsyncClient) -> tuple[int, str]:
    issued = await mac.post("/v1/pairing")
    assert issued.status_code == 200
    assert (await phone.post("/v1/pairing")).status_code == 404
    exchange = await phone.post(
        "/v1/pairing/exchange",
        json={"code": issued.json()["code"], "device_name": "Phone"},
        headers={"Tailscale-User-Login": "owner@example.test"},
    )
    assert exchange.status_code == 200
    device = cast(int, exchange.json()["device_id"])
    approved = await mac.post(f"/v1/pairing/pending/{device}/decision", json={"allow": True})
    assert approved.status_code == 204
    return device, cast(str, exchange.json()["token"])


def test_removing_a_phone_ends_sse_and_live_websocket(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    chat = ConversationStore(settings.database_path).create_conversation("fixture")
    runs = RunStore(settings.database_path)
    run = runs.create_run(chat.id)
    runs.append_event(run.id, TextDelta("Before revoke."))

    async def check() -> None:
        async with _serve(app) as (mac_url, phone_url):
            auth = {
                "X-Max-API": str(API_VERSION),
                "Authorization": f"Bearer {file.read_text().strip()}",
            }
            async with (
                httpx.AsyncClient(
                    base_url=mac_url, headers=auth, timeout=HANG_GUARD_SECONDS, trust_env=False
                ) as mac,
                httpx.AsyncClient(
                    base_url=phone_url, timeout=HANG_GUARD_SECONDS, trust_env=False
                ) as phone,
            ):
                device, token = await _pair(mac, phone)
                phone_auth = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
                ws_url = phone_url.replace("http://", "ws://", 1) + "/v1/live"
                async with (
                    connect(
                        ws_url, proxy=None, additional_headers={"X-Max-API": str(API_VERSION)}
                    ) as live,
                    phone.stream("GET", f"/v1/runs/{run.id}/events", headers=phone_auth) as sse,
                ):
                    await live.send(json.dumps({"token": token}))
                    await live.send(json.dumps({}))
                    assert "expected watch browser" in str(await live.recv())
                    assert sse.status_code == 200
                    lines = sse.aiter_lines()
                    async with asyncio.timeout(HANG_GUARD_SECONDS):
                        async for line in lines:
                            if "Before revoke." in line:
                                break
                        removed = await mac.delete(f"/v1/devices/{device}")
                        assert removed.status_code == 204
                        runs.append_event(run.id, TextDelta("After revoke."))
                        more = [line async for line in lines]
                        assert not any("After revoke." in line for line in more)
                        try:
                            await live.recv()
                        except ConnectionClosed as closed:
                            assert closed.rcvd is not None and closed.rcvd.code == 4401
                        else:
                            raise AssertionError("Revocation did not close the live socket")
                assert (await phone.get("/v1/version", headers=phone_auth)).status_code == 401

    asyncio.run(check())


def test_mac_receives_a_pending_pairing_snapshot(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)

    async def check() -> None:
        async with _serve(app) as (mac_url, phone_url):
            auth = {
                "X-Max-API": str(API_VERSION),
                "Authorization": f"Bearer {file.read_text().strip()}",
            }
            async with (
                httpx.AsyncClient(
                    base_url=mac_url, headers=auth, timeout=HANG_GUARD_SECONDS, trust_env=False
                ) as mac,
                httpx.AsyncClient(
                    base_url=phone_url, timeout=HANG_GUARD_SECONDS, trust_env=False
                ) as phone,
                mac.stream("GET", "/v1/pairing/events") as events,
            ):
                assert events.status_code == 200
                lines = events.aiter_lines()
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    async for line in lines:
                        if line.startswith("data:"):
                            assert line == "data: []"
                            break
                    issued = await mac.post("/v1/pairing")
                    code = issued.json()["code"]
                    reply = await phone.post(
                        "/v1/pairing/exchange", json={"code": code, "device_name": "Visible phone"}
                    )
                    assert reply.status_code == 200
                    async for line in lines:
                        if line.startswith("data:"):
                            assert "Visible phone" in line
                            assert reply.json()["token"] not in line
                            assert code not in line
                            return
                    raise AssertionError("Pending device did not reach the Mac stream")

    asyncio.run(check())


def test_pending_stream_carries_proof_key(tmp_path: Path) -> None:
    """The pairing events stream tells the Mac whether the pending device
    enrolled a proof key, without sending the key itself."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    key_text = encode_base64url(der)

    async def check() -> None:
        async with _serve(app) as (mac_url, phone_url):
            auth = {
                "X-Max-API": str(API_VERSION),
                "Authorization": f"Bearer {file.read_text().strip()}",
            }
            async with (
                httpx.AsyncClient(
                    base_url=mac_url, headers=auth, timeout=HANG_GUARD_SECONDS, trust_env=False
                ) as mac,
                httpx.AsyncClient(
                    base_url=phone_url, timeout=HANG_GUARD_SECONDS, trust_env=False
                ) as phone,
                mac.stream("GET", "/v1/pairing/events") as events,
            ):
                assert events.status_code == 200
                lines = events.aiter_lines()
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    async for line in lines:
                        if line.startswith("data:"):
                            assert line == "data: []"
                            break
                    issued = await mac.post("/v1/pairing")
                    code = issued.json()["code"]
                    reply = await phone.post(
                        "/v1/pairing/exchange",
                        json={
                            "code": code,
                            "device_name": "Keyed phone",
                            "proof_public_key": key_text,
                        },
                    )
                    assert reply.status_code == 200
                    async for line in lines:
                        if line.startswith("data:"):
                            assert "Keyed phone" in line
                            assert '"proof_key": true' in line
                            assert key_text not in line
                            assert reply.json()["token"] not in line
                            return
                    raise AssertionError("Pending device did not reach the Mac stream")

    asyncio.run(check())
