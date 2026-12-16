"""Integration test: a restarted maxd ends the run a crash left in flight.

The first app streams one text delta and never finishes; the test reads
that frame, stops the server (the crash) and builds a second app on the
same data directory (the restart). The second app must mark the old run
failed, append one terminal ``interrupted`` event and let a resuming SSE
client read it and stop.
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import cast

import httpx
import uvicorn
from fastapi import FastAPI

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from support.waits import HANG_GUARD_SECONDS


class HangingProvider:
    """Streams one text delta and then never yields again."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta(text="partial")
        await asyncio.Event().wait()


def _start_server(app: FastAPI) -> tuple[httpx.Client, uvicorn.Server, threading.Thread]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = cast("tuple[str, int]", sock.getsockname())[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}", timeout=HANG_GUARD_SECONDS, trust_env=False
    )
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while True:
        try:
            if client.get("/v1/health", timeout=HANG_GUARD_SECONDS).status_code == 200:
                return client, server, thread
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            raise AssertionError("server did not start")
        time.sleep(0.05)


def _stop_server(client: httpx.Client, server: uvicorn.Server, thread: threading.Thread) -> None:
    client.close()
    server.should_exit = True
    thread.join(timeout=HANG_GUARD_SECONDS)


def _auth_headers(token: str) -> dict[str, str]:
    return {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}


def _parse_frames(lines: Iterator[str]) -> Iterator[JsonObject]:
    data = ""
    for line in lines:
        if line.startswith("data: "):
            data = line[6:]
        elif line == "" and data:
            yield cast(JsonObject, json.loads(data))
            data = ""


def _first_frame(client: httpx.Client, headers: dict[str, str], run_id: str) -> JsonObject:
    """Read one frame, then drop the connection the way a crash does."""
    with client.stream(
        "GET", f"/v1/runs/{run_id}/events", headers=headers, timeout=HANG_GUARD_SECONDS
    ) as response:
        assert response.status_code == 200
        for frame in _parse_frames(response.iter_lines()):
            return frame
    raise AssertionError("the run streamed no frame")


def _start_a_run_and_crash(tmp_path: Path) -> tuple[Settings, str, str]:
    """First app: start a run, take one frame, stop the server mid-run."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, HangingProvider())
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        created = client.post(
            "/v1/conversations", json={}, headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert created.status_code == 201
        conversation_id = str(created.json()["id"])
        posted = client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"text": "hi"},
            headers=headers,
            timeout=HANG_GUARD_SECONDS,
        )
        assert posted.status_code == 201
        run_id = str(posted.json()["run_id"])
        assert _first_frame(client, headers, run_id)["type"] == "text_delta"
    finally:
        _stop_server(client, server, thread)
    return settings, token, run_id


def _resumed_frames(client: httpx.Client, headers: dict[str, str], run_id: str) -> list[JsonObject]:
    frames: list[JsonObject] = []
    with client.stream(
        "GET", f"/v1/runs/{run_id}/events", headers=headers, timeout=HANG_GUARD_SECONDS
    ) as response:
        assert response.status_code == 200
        frames.extend(_parse_frames(response.iter_lines()))
    return frames


def test_restart_marks_the_in_flight_run_interrupted(tmp_path: Path) -> None:
    settings, token, run_id = _start_a_run_and_crash(tmp_path)
    in_flight = RunStore(settings.database_path).get_run(run_id)
    assert in_flight is not None
    assert in_flight.status == "running"
    assert in_flight.finished_at is None

    # The restart: a new app on the same data directory recovers at startup.
    restarted = create_app(settings, None)
    client, server, thread = _start_server(restarted)
    try:
        headers = _auth_headers(token)
        stored = RunStore(settings.database_path).get_run(run_id)
        assert stored is not None
        assert stored.status == "error"
        assert stored.finished_at is not None

        frames = _resumed_frames(client, headers, run_id)
        assert [frame["type"] for frame in frames] == ["text_delta", "error"]
        assert frames[1] == {
            "type": "error",
            "code": "interrupted",
            "message": "maxd stopped before this run finished",
            "error_detail": {
                "kind": "engine_restarted",
                "required_provider": None,
                "configured_provider": None,
            },
        }
    finally:
        _stop_server(client, server, thread)
