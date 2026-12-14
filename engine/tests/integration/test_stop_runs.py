"""Integration test: stopping runs from the API.

A slow fake provider streams one delta, then stalls. The test stops it
mid-stream and checks the run ends with exactly one terminal error event
(code ``interrupted``), the SSE stream ends, and the kill switch stops
every in-flight run. A fast provider covers stopping a finished run.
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
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    StreamEvent,
    TextDelta,
    Usage,
)
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.waits import HANG_GUARD_SECONDS

_STOP_DETAIL = {"kind": "owner_stopped", "required_provider": None, "configured_provider": None}


class SlowProvider:
    """Streams one text delta, then stalls until the run is cancelled."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert messages[-1].role == "user"
        yield TextDelta(text="Hello")
        await asyncio.sleep(60)
        yield Done()


class FastProvider:
    """Streams two text deltas, usage, then done."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert messages[-1].role == "user"
        yield TextDelta(text="Hello")
        yield TextDelta(text=" world")
        yield Usage(input_tokens=3, output_tokens=2)
        yield Done()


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
            health = client.get("/v1/health", timeout=HANG_GUARD_SECONDS)
            if health.status_code == 200:
                break
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            raise AssertionError("server did not start")
        time.sleep(0.05)
    return client, server, thread


def _stop_server(client: httpx.Client, server: uvicorn.Server, thread: threading.Thread) -> None:
    client.close()
    server.should_exit = True
    thread.join(timeout=HANG_GUARD_SECONDS)


def _auth_headers(token: str) -> dict[str, str]:
    return {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}


def _parse_frames(lines: Iterator[str]) -> Iterator[tuple[int, JsonObject]]:
    event_id = 0
    data = ""
    for line in lines:
        if line.startswith("id: "):
            event_id = int(line[4:])
        elif line.startswith("data: "):
            data = line[6:]
        elif line == "" and data:
            yield event_id, cast(JsonObject, json.loads(data))
            data = ""


def _start_app(tmp_path: Path, provider: SlowProvider | FastProvider) -> tuple[str, FastAPI]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return token, app


def _create_conversation(client: httpx.Client, headers: dict[str, str]) -> str:
    created = client.post("/v1/conversations", json={}, headers=headers, timeout=HANG_GUARD_SECONDS)
    assert created.status_code == 201
    return str(created.json()["id"])


def _post_message(client: httpx.Client, headers: dict[str, str], conversation_id: str) -> str:
    posted = client.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"text": "hi"},
        headers=headers,
        timeout=HANG_GUARD_SECONDS,
    )
    assert posted.status_code == 201
    return str(posted.json()["run_id"])


def _active_runs(client: httpx.Client, headers: dict[str, str]) -> list[JsonObject]:
    active = client.get("/v1/runs/active", headers=headers, timeout=HANG_GUARD_SECONDS)
    assert active.status_code == 200
    return cast("list[JsonObject]", active.json())


def _stream_frames(
    client: httpx.Client,
    headers: dict[str, str],
    run_id: str,
    limit: int | None,
) -> list[tuple[int, JsonObject]]:
    """Collect SSE frames; ``limit`` disconnects early, ``None`` reads all."""
    frames: list[tuple[int, JsonObject]] = []
    with client.stream(
        "GET", f"/v1/runs/{run_id}/events", headers=headers, timeout=HANG_GUARD_SECONDS
    ) as response:
        assert response.status_code == 200
        for event_id, payload in _parse_frames(response.iter_lines()):
            frames.append((event_id, payload))
            if limit is not None and len(frames) >= limit:
                break
    return frames


def _collect_in_thread(
    base_url: httpx.URL,
    headers: dict[str, str],
    run_id: str,
    frames: list[tuple[int, JsonObject]],
    first_frame: threading.Event,
) -> None:
    """Collect SSE frames until the stream ends; signals on the first frame."""
    client = httpx.Client(base_url=base_url, timeout=HANG_GUARD_SECONDS, trust_env=False)
    try:
        with client.stream(
            "GET", f"/v1/runs/{run_id}/events", headers=headers, timeout=HANG_GUARD_SECONDS
        ) as response:
            assert response.status_code == 200
            for event_id, payload in _parse_frames(response.iter_lines()):
                frames.append((event_id, payload))
                first_frame.set()
    finally:
        client.close()


def _wait_until_done(client: httpx.Client, headers: dict[str, str]) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while _active_runs(client, headers):
        if time.monotonic() > deadline:
            raise AssertionError("the run did not finish")
        time.sleep(0.05)


def test_stop_mid_stream_ends_the_run_as_interrupted(tmp_path: Path) -> None:
    token, app = _start_app(tmp_path, SlowProvider())
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        conversation_id = _create_conversation(client, headers)
        run_id = _post_message(client, headers, conversation_id)

        frames: list[tuple[int, JsonObject]] = []
        first_frame = threading.Event()
        collector = threading.Thread(
            target=_collect_in_thread,
            args=(client.base_url, headers, run_id, frames, first_frame),
            daemon=True,
        )
        collector.start()
        assert first_frame.wait(timeout=HANG_GUARD_SECONDS), "no event arrived before the stop"

        active = _active_runs(client, headers)
        assert len(active) == 1
        assert active[0]["id"] == run_id
        assert active[0]["conversation_id"] == conversation_id
        assert active[0]["schedule_id"] is None
        assert isinstance(active[0]["created_at"], str)

        stopped = client.post(
            f"/v1/runs/{run_id}/stop", headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert stopped.status_code == 204
        collector.join(timeout=HANG_GUARD_SECONDS)
        assert not collector.is_alive(), "the SSE stream did not end after the stop"

        assert [event_id for event_id, _ in frames] == [1, 2]
        assert [payload["type"] for _, payload in frames] == ["text_delta", "error"]
        assert frames[0][1]["text"] == "Hello"
        assert frames[1][1] == {
            "type": "error",
            "code": "interrupted",
            "message": "Stopped by the owner.",
            "error_detail": _STOP_DETAIL,
        }

        assert _active_runs(client, headers) == []
        stopped_again = client.post(
            f"/v1/runs/{run_id}/stop", headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert stopped_again.status_code == 409
        assert stopped_again.json() == {"detail": "This run has already finished."}

        messages = client.get(
            f"/v1/conversations/{conversation_id}/messages",
            headers=headers,
            timeout=HANG_GUARD_SECONDS,
        )
        assert messages.status_code == 200
        listed = cast("list[JsonObject]", messages.json())
        assert len(listed) == 1
        assert listed[0]["role"] == "user"
        assert listed[0]["text"] == "hi"
        assert listed[0]["failure"] == {
            "code": "interrupted",
            "message": "Stopped by the owner.",
            "error_detail": _STOP_DETAIL,
            "can_resume": False,
        }
    finally:
        _stop_server(client, server, thread)


def test_stop_finished_run_returns_409_and_unknown_run_returns_404(tmp_path: Path) -> None:
    token, app = _start_app(tmp_path, FastProvider())
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        conversation_id = _create_conversation(client, headers)
        run_id = _post_message(client, headers, conversation_id)
        _wait_until_done(client, headers)

        stopped = client.post(
            f"/v1/runs/{run_id}/stop", headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert stopped.status_code == 409
        assert stopped.json() == {"detail": "This run has already finished."}

        missing = client.post("/v1/runs/missing/stop", headers=headers, timeout=HANG_GUARD_SECONDS)
        assert missing.status_code == 404
        assert missing.json() == {"detail": "run not found"}

        frames = _stream_frames(client, headers, run_id, None)
        assert [payload["type"] for _, payload in frames] == [
            "text_delta",
            "text_delta",
            "usage",
            "done",
        ]
    finally:
        _stop_server(client, server, thread)


def test_kill_switch_stops_every_in_flight_run(tmp_path: Path) -> None:
    token, app = _start_app(tmp_path, SlowProvider())
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        first_id = _post_message(client, headers, _create_conversation(client, headers))
        second_id = _post_message(client, headers, _create_conversation(client, headers))

        active = _active_runs(client, headers)
        assert [run["id"] for run in active] == [first_id, second_id]

        killed = client.post("/v1/runs/stop", headers=headers, timeout=HANG_GUARD_SECONDS)
        assert killed.status_code == 200
        assert killed.json() == {"stopped": [first_id, second_id]}

        assert _active_runs(client, headers) == []

        for run_id in (first_id, second_id):
            frames = _stream_frames(client, headers, run_id, None)
            assert [payload["type"] for _, payload in frames] == ["text_delta", "error"]
            assert frames[-1][1] == {
                "type": "error",
                "code": "interrupted",
                "message": "Stopped by the owner.",
                "error_detail": _STOP_DETAIL,
            }
    finally:
        _stop_server(client, server, thread)
