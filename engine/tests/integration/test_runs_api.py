"""Integration test: runs API against the real app under uvicorn.

A fake provider streams text deltas, usage and done. The test disconnects
mid-stream and resumes from Last-Event-ID, asserting the full event order
with no gaps and no repeats.
"""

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

from maxd.agent.prompt_version import PROMPT_VERSION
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
from maxd.store import DeviceTokenStore, RunStore
from support.waits import HANG_GUARD_SECONDS


class FakeProvider:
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


def _create_conversation_and_token(
    tmp_path: Path,
) -> tuple[Settings, str, FastAPI]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, FakeProvider())
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return settings, token, app


def _post_message(client: httpx.Client, headers: dict[str, str], conversation_id: str) -> str:
    posted = client.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"text": "hi"},
        headers=headers,
        timeout=HANG_GUARD_SECONDS,
    )
    assert posted.status_code == 201
    return str(posted.json()["run_id"])


def _stream_frames(
    client: httpx.Client,
    headers: dict[str, str],
    run_id: str,
    last_event_id: str | None,
    limit: int | None,
) -> list[tuple[int, JsonObject]]:
    """Collect SSE frames; ``limit`` disconnects early, ``None`` reads all."""
    request_headers = dict(headers)
    if last_event_id is not None:
        request_headers["Last-Event-ID"] = last_event_id
    frames: list[tuple[int, JsonObject]] = []
    with client.stream(
        "GET", f"/v1/runs/{run_id}/events", headers=request_headers, timeout=HANG_GUARD_SECONDS
    ) as response:
        assert response.status_code == 200
        for event_id, payload in _parse_frames(response.iter_lines()):
            frames.append((event_id, payload))
            if limit is not None and len(frames) >= limit:
                break
    return frames


def test_run_streams_resumes_and_persists_assistant_message(tmp_path: Path) -> None:
    _, token, app = _create_conversation_and_token(tmp_path)
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        created = client.post(
            "/v1/conversations",
            json={"title": "greeting"},
            headers=headers,
            timeout=HANG_GUARD_SECONDS,
        )
        assert created.status_code == 201
        conversation_id = str(created.json()["id"])

        # An empty conversation is not listed until its first message.
        listed = client.get("/v1/conversations", headers=headers, timeout=HANG_GUARD_SECONDS)
        assert listed.status_code == 200
        assert listed.json() == []

        run_id = _post_message(client, headers, conversation_id)
        listed = client.get("/v1/conversations", headers=headers, timeout=HANG_GUARD_SECONDS)
        assert [item["id"] for item in listed.json()] == [conversation_id]
        frames = _stream_frames(client, headers, run_id, None, 2)
        frames.extend(_stream_frames(client, headers, run_id, "2", None))

        assert [event_id for event_id, _ in frames] == [1, 2, 3, 4]
        assert [payload["type"] for _, payload in frames] == [
            "text_delta",
            "text_delta",
            "usage",
            "done",
        ]
        assert frames[0][1]["text"] == "Hello"
        assert frames[1][1]["text"] == " world"
        assert frames[2][1] == {
            "type": "usage",
            "input_tokens": 3,
            "output_tokens": 2,
        }

        messages = client.get(
            f"/v1/conversations/{conversation_id}/messages",
            headers=headers,
            timeout=HANG_GUARD_SECONDS,
        )
        assert messages.status_code == 200
        assert [(message["role"], message["text"]) for message in messages.json()] == [
            ("user", "hi"),
            ("assistant", "Hello world"),
        ]
        # The run records the system prompt version it was built with.
        assert (
            RunStore(Settings(data_dir=tmp_path).database_path).prompt_version(run_id)
            == PROMPT_VERSION
        )
    finally:
        _stop_server(client, server, thread)


def test_run_without_provider_emits_unavailable_error(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        created = client.post(
            "/v1/conversations", json={}, headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert created.status_code == 201
        conversation_id = str(created.json()["id"])

        run_id = _post_message(client, headers, conversation_id)
        frames = _stream_frames(client, headers, run_id, None, None)

        assert len(frames) == 1
        assert frames[0][1]["type"] == "error"
        assert frames[0][1]["code"] == "unavailable"

        messages = client.get(
            f"/v1/conversations/{conversation_id}/messages",
            headers=headers,
            timeout=HANG_GUARD_SECONDS,
        )
        assert [(m["role"], m["text"]) for m in messages.json()] == [("user", "hi")]
        # No prompt was built, so none is recorded.
        assert RunStore(settings.database_path).prompt_version(run_id) is None
    finally:
        _stop_server(client, server, thread)


def test_invalid_last_event_id_returns_400(tmp_path: Path) -> None:
    _, token, app = _create_conversation_and_token(tmp_path)
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        created = client.post(
            "/v1/conversations", json={}, headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert created.status_code == 201
        conversation_id = str(created.json()["id"])

        run_id = _post_message(client, headers, conversation_id)
        for bad_value in ("-1", "abc", "1.5"):
            response = client.get(
                f"/v1/runs/{run_id}/events",
                headers={**headers, "Last-Event-ID": bad_value},
                timeout=HANG_GUARD_SECONDS,
            )
            assert response.status_code == 400
            assert response.json() == {"detail": "Last-Event-ID must be a non-negative integer"}
    finally:
        _stop_server(client, server, thread)


def test_unknown_conversation_and_run_return_404(tmp_path: Path) -> None:
    _, token, app = _create_conversation_and_token(tmp_path)
    client, server, thread = _start_server(app)
    try:
        headers = _auth_headers(token)
        missing_messages = client.get(
            "/v1/conversations/missing/messages", headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert missing_messages.status_code == 404
        missing_post = client.post(
            "/v1/conversations/missing/messages",
            json={"text": "hi"},
            headers=headers,
            timeout=HANG_GUARD_SECONDS,
        )
        assert missing_post.status_code == 404
        missing_events = client.get(
            "/v1/runs/missing/events", headers=headers, timeout=HANG_GUARD_SECONDS
        )
        assert missing_events.status_code == 404
    finally:
        _stop_server(client, server, thread)
