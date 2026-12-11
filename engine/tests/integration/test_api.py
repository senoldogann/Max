"""Integration test: the real app under uvicorn on a free port."""

import socket
import threading
import time
from pathlib import Path
from typing import cast

import httpx
import uvicorn

from maxd import __version__
from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


def test_health_version_and_auth(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = cast(tuple[str, int], sock.getsockname())[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False)
    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                health = client.get("/v1/health", timeout=1)
                if health.status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                raise AssertionError("server did not start")
            time.sleep(0.05)

        assert health.json() == {"status": "ok"}

        unauthenticated = client.get("/v1/version", timeout=5)
        assert unauthenticated.status_code == 401
        assert unauthenticated.json() == {"detail": "missing or invalid device token"}

        wrong_token = client.get(
            "/v1/version",
            headers={"Authorization": "Bearer wrong"},
            timeout=5,
        )
        assert wrong_token.status_code == 401

        version = client.get(
            "/v1/version",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
        assert version.status_code == 200
        assert version.json() == {
            "api_version": 2,
            "engine_version": __version__,
            "chat_queue": True,
        }
    finally:
        client.close()
        server.should_exit = True
        thread.join(timeout=5)
