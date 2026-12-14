"""Shared steps for attachment tests over the real app: a client, a chat, an upload."""

import time
from collections.abc import AsyncIterator
from typing import cast
from uuid import UUID, uuid4

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.attachments.names import encode_header_name
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, Provider, StreamEvent
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from support.waits import HANG_GUARD_SECONDS


class RecordingProvider:
    """Answers ``Done`` and keeps the history of every call."""

    def __init__(self) -> None:
        self.calls: list[list[ChatMessage]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del system_prompt, mcp, choice
        self.calls.append(list(messages))
        yield Done()


def client_for(settings: Settings, provider: Provider) -> httpx.Client:
    """A device-authenticated test client for an engine built from ``settings``."""
    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )


def conversation(client: httpx.Client) -> str:
    created = client.post("/v1/conversations", json={})
    assert created.status_code == 201
    return str(created.json()["id"])


def put_upload(
    client: httpx.Client, conversation_id: str, data: bytes, name: str, key: UUID
) -> httpx.Response:
    return client.put(
        f"/v1/attachments/{key}",
        content=data,
        headers={
            "X-Max-Conversation-Id": conversation_id,
            "X-Max-Filename": encode_header_name(name),
        },
    )


def upload(client: httpx.Client, conversation_id: str, data: bytes, name: str) -> str:
    """Upload ``data`` under a fresh id and return the id; the upload must succeed."""
    key = uuid4()
    response = put_upload(client, conversation_id, data, name, key)
    assert response.status_code == 201, response.text
    return str(key)


def wait_finished(settings: Settings, run_id: str) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while time.monotonic() < deadline:
        run = RunStore(settings.database_path).get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            return
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not finish")


def go_provider(bodies: list[bytes]) -> OpenCodeGo:
    """A real OpenCode Go provider on a mock wire that records each request.

    A Go run plan is only valid for the real provider (task 374), so a test
    that switches Max to opencode-go observes the wire instead of a
    recording double; every request answers a plain stop.
    """

    def reply(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"ok"},'
            '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
        )

    remote = httpx.AsyncClient(transport=httpx.MockTransport(reply))
    return OpenCodeGo(remote, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ())
