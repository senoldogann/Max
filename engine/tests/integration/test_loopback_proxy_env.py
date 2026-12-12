"""The local MCP client reaches 127.0.0.1 under a hostile proxy environment.

Task 300, found in muse2's and muse3's Linux VMs: ``NO_PROXY`` there carries
an IPv6 ``::1`` entry, and httpx reading the proxy environment raises
``InvalidURL`` (``Invalid port: ':1]'``) while building a client, before any
request is made. A loopback call must never go through a proxy, and an odd
proxy environment must never break it, so the client is built with
``trust_env=False``. This test sets a dead proxy and the ``::1`` bypass entry
on purpose and still reaches the local server.
"""

import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
import uvicorn
from fastapi import FastAPI

from support.mcp_client import mcp_http_client
from support.waits import HANG_GUARD_SECONDS

_PROXY_VARS = ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")


@asynccontextmanager
async def _serve(listener: socket.socket, app: FastAPI) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


async def _ping() -> dict[str, bool]:
    app = FastAPI()

    @app.get("/ping")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = int(listener.getsockname()[1])
        async with (
            _serve(listener, app),
            asyncio.timeout(HANG_GUARD_SECONDS),
            mcp_http_client("test-token") as client,
        ):
            response = await client.get(f"http://127.0.0.1:{port}/ping")
            response.raise_for_status()
            return response.json()


def test_local_mcp_client_ignores_a_hostile_proxy_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _PROXY_VARS:
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,::1,[::1]")
    monkeypatch.setenv("no_proxy", "localhost,127.0.0.1,::1,[::1]")
    assert asyncio.run(_ping()) == {"ok": True}
