"""A real send, a busy chat and a replay, joined by the app's request id (task 366).

The run is driven through the API with a provider that waits, so a second
send is really queued and a repeated send is really a replay. Every line of
the run is then read back from a real sink file.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.listeners import Listeners
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore

_FIRST = "3f2b1c1c-0000-4000-8000-000000000001"
_SECOND = "3f2b1c1c-0000-4000-8000-000000000002"
_THIRD = "3f2b1c1c-0000-4000-8000-000000000003"
_REPLAY = "3f2b1c1c-0000-4000-8000-000000000004"
_UNKNOWN = "3f2b1c1c-0000-4000-8000-000000000005"
_WAIT_SECONDS = 10.0


class _HeldProvider:
    """One delta, then a wait: the run stays running until the test releases it."""

    def __init__(self) -> None:
        self._release = False

    def release(self) -> None:
        self._release = True

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta(text="Hello")
        while not self._release:
            await asyncio.sleep(0.01)
        yield Done()


def _lines(log_dir: Path) -> list[dict[str, object]]:
    path = log_dir / SINK_FILE_NAME
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def _wait_for_done(store: RunStore, run_ids: list[str], provider: _HeldProvider) -> None:
    provider.release()
    deadline = time.monotonic() + _WAIT_SECONDS
    while time.monotonic() < deadline:
        runs = [store.get_run(run_id) for run_id in run_ids]
        if all(run is not None and run.status in ("done", "error") for run in runs):
            return
        time.sleep(0.02)
    raise AssertionError("the runs did not finish")


def test_a_send_a_busy_chat_and_a_replay_join_by_request_id(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    log_dir = tmp_path / "logs"
    provider = _HeldProvider()
    # The engine serves its app behind Listeners, which writes request_answered.
    engine = create_app(settings, provider)
    app = Listeners(engine, engine, 0)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    chat = ConversationStore(settings.database_path).create_conversation(None)
    runs = RunStore(settings.database_path)
    set_sink(DiagnosticsSink(log_dir, utc_now))
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    message_id = uuid4().hex
    try:
        with TestClient(app, headers=headers) as raw:
            client = cast(httpx.Client, raw)
            first = client.post(
                f"/v1/conversations/{chat.id}/messages",
                json={"text": "first"},
                headers={"X-Max-Request-Id": _FIRST},
            )
            assert first.status_code == 201
            # The chat is busy, so this send waits for a turn.
            second = client.post(
                f"/v1/conversations/{chat.id}/messages",
                json={"text": "second"},
                headers={"X-Max-Request-Id": _SECOND},
            )
            assert second.status_code == 201
            assert second.json()["run_state"] == "queued"
            third = client.put(
                f"/v1/conversations/{chat.id}/messages/{message_id}",
                json={"text": "third"},
                headers={"X-Max-Request-Id": _THIRD},
            )
            assert third.status_code == 201
            # The same message id again: the same run, not a second one.
            replay = client.put(
                f"/v1/conversations/{chat.id}/messages/{message_id}",
                json={"text": "third"},
                headers={"X-Max-Request-Id": _REPLAY},
            )
            assert replay.status_code == 201
            assert replay.json()["run_id"] == third.json()["run_id"]
            missing = client.get("/v1/no-such-route", headers={"X-Max-Request-Id": _UNKNOWN})
            assert missing.status_code == 404
            _wait_for_done(
                runs,
                [first.json()["run_id"], second.json()["run_id"], third.json()["run_id"]],
                provider,
            )
    finally:
        set_sink(None)

    lines = _lines(log_dir)
    admitted = {line["request_id"]: line for line in lines if line["kind"] == "run_admitted"}
    assert admitted[_FIRST]["outcome"] == "created"
    assert admitted[_SECOND]["outcome"] == "queued"
    assert admitted[_THIRD]["outcome"] == "queued"
    assert admitted[_REPLAY]["outcome"] == "replayed"
    assert admitted[_REPLAY]["run_id"] == admitted[_THIRD]["run_id"]

    # From the app's first request id alone: its run, and every line of it.
    run_id = admitted[_FIRST]["run_id"]
    kinds = {line["kind"] for line in lines if line.get("run_id") == run_id}
    assert {"run_admitted", "provider_call", "run_finalized"} <= kinds
    assert {line["kind"] for line in lines if line.get("request_id") == _FIRST} == {
        "run_admitted",
        "request_answered",
    }

    # Each admitted line names the run the API returned for that request, not
    # merely a run of the chat.
    assert admitted[_FIRST]["run_id"] == first.json()["run_id"]
    assert admitted[_SECOND]["run_id"] == second.json()["run_id"]
    assert admitted[_THIRD]["run_id"] == third.json()["run_id"]

    # The answered line carries the matched route's template, never the path.
    answered = {line["request_id"]: line for line in lines if line["kind"] == "request_answered"}
    assert answered[_FIRST]["route"] == "/v1/conversations/{conversation_id}/messages"
    assert answered[_UNKNOWN]["status"] == 404
    assert answered[_UNKNOWN]["route"] == "<other>"
    assert all(chat.id not in json.dumps(line) for line in lines)
