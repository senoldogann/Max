"""Integration test: a message whose run was interrupted says why left a reply.

The test stores a user message and a run still in flight, then builds the app,
which recovers the run at startup. The messages route must then carry the run's
terminal error, so the chat can show it after a restart.
"""

import socket
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
import uvicorn
from fastapi import FastAPI

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from support.waits import HANG_GUARD_SECONDS


class FakeProvider:
    """Streams one text delta, then done."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta(text="Hello")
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


def _messages(
    client: httpx.Client, headers: dict[str, str], conversation_id: str
) -> list[JsonObject]:
    response = client.get(
        f"/v1/conversations/{conversation_id}/messages", headers=headers, timeout=HANG_GUARD_SECONDS
    )
    assert response.status_code == 200
    return cast("list[JsonObject]", response.json())


def test_a_recovered_run_marks_the_message_it_never_replied_to(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    conversations = ConversationStore(settings.database_path)
    conversation = conversations.create_conversation(None)
    conversations.add_message(conversation.id, "user", "hi")
    runs = RunStore(settings.database_path)
    crashed = runs.create_run(conversation.id)
    stored = runs.get_run(crashed.id)
    assert stored is not None
    assert stored.status == "running"

    client, server, thread = _start_server(create_app(settings, None))
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    try:
        messages = _messages(
            client,
            {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            conversation.id,
        )
        assert [message["role"] for message in messages] == ["user"]
        assert messages[0]["failure"] == {
            "code": "interrupted",
            "message": "maxd stopped before this run finished",
            "error_detail": {
                "kind": "engine_restarted",
                "required_provider": None,
                "configured_provider": None,
            },
            "can_resume": True,
        }
        recovered = runs.get_run(crashed.id)
        assert recovered is not None
        assert recovered.status == "error"
    finally:
        _stop_server(client, server, thread)


def test_a_replied_run_leaves_the_message_without_a_failure(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client, server, thread = _start_server(create_app(settings, FakeProvider()))
    try:
        headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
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
        with client.stream(
            "GET", f"/v1/runs/{run_id}/events", headers=headers, timeout=HANG_GUARD_SECONDS
        ) as response:
            assert response.status_code == 200
            for _line in response.iter_lines():
                pass

        messages = _messages(client, headers, conversation_id)
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert messages[0]["failure"] is None
    finally:
        _stop_server(client, server, thread)
