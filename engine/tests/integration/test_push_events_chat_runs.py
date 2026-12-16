"""A chat reply pushes once, and only while no device reads the run.

The app runs under uvicorn with its real SSE route, so the stream is what
registers the watcher; a recording sender stands in for APNs, so nothing
here needs a key or a network. The watched run waits for its test to open
the stream before it ends, which makes the watched case exact instead of a
timing guess; the flag stays set, so the unwatched run that follows ends at
once.
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import httpx
import uvicorn
from fastapi import FastAPI

from maxd.api import create_app
from maxd.approvals.broker import ApprovalBroker
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.notify.notifier import PushNotifier, drain
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.push_fixture import APPROVAL_SECONDS, DEVICE_A, RecordingSender, alert, alerts
from support.waits import HANG_GUARD_SECONDS

REPLY = "Checked the inbox: 3 new messages."
FAILURE = "provider failed"


class GatedProvider:
    """One reply that waits for the test to open its stream before it ends."""

    def __init__(self, terminal: Done | Error) -> None:
        self._terminal = terminal
        self.finish = threading.Event()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.loop = asyncio.get_running_loop()
        yield TextDelta(REPLY)
        await asyncio.to_thread(self.finish.wait, HANG_GUARD_SECONDS)
        yield self._terminal


@dataclass(frozen=True, slots=True)
class ChatApp:
    settings: Settings
    app: FastAPI
    client: httpx.Client
    server: uvicorn.Server
    thread: threading.Thread
    headers: dict[str, str]
    sender: RecordingSender
    notifier: PushNotifier
    provider: GatedProvider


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


def _serve(tmp_path: Path, provider: GatedProvider) -> ChatApp:
    """The real app with a recording push sender attached to its broker."""
    app = create_app(Settings(data_dir=tmp_path), provider)
    settings = cast(Settings, app.state.settings)
    devices = DeviceTokenStore(settings.database_path)
    token = devices.create_device_token("fixture phone")
    device_id = devices.device_id(token)
    assert device_id is not None
    devices.set_push_token(device_id, DEVICE_A, "sandbox")
    watchers = cast(RunWatchers, app.state.run_watchers)
    sender = RecordingSender("sent")
    notifier = PushNotifier(
        sender,
        devices,
        ScheduleStore(settings.database_path),
        APPROVAL_SECONDS,
        watchers,
        PushPreferenceStore(settings.database_path),
    )
    cast(ApprovalBroker, app.state.approval_broker).notify = notifier
    client, server, thread = _start_server(app)
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    return ChatApp(settings, app, client, server, thread, headers, sender, notifier, provider)


def _stop(chat: ChatApp) -> None:
    chat.client.close()
    chat.server.should_exit = True
    chat.thread.join(timeout=HANG_GUARD_SECONDS)


def _new_chat(chat: ChatApp) -> str:
    created = chat.client.post(
        "/v1/conversations", json={}, headers=chat.headers, timeout=HANG_GUARD_SECONDS
    )
    assert created.status_code == 201
    return str(created.json()["id"])


def _post(chat: ChatApp, conversation_id: str, text: str) -> str:
    posted = chat.client.post(
        f"/v1/conversations/{conversation_id}/messages",
        json={"text": text},
        headers=chat.headers,
        timeout=HANG_GUARD_SECONDS,
    )
    assert posted.status_code == 201
    return str(posted.json()["run_id"])


def _parse_frames(lines: Iterator[str]) -> Iterator[JsonObject]:
    data = ""
    for line in lines:
        if line.startswith("data: "):
            data = line[6:]
        elif line == "" and data:
            yield cast(JsonObject, json.loads(data))
            data = ""


def _read_watched(chat: ChatApp, run_id: str) -> list[JsonObject]:
    """Hold the run's stream the way an open chat does, until its end."""
    frames: list[JsonObject] = []
    with chat.client.stream(
        "GET", f"/v1/runs/{run_id}/events", headers=chat.headers, timeout=HANG_GUARD_SECONDS
    ) as response:
        assert response.status_code == 200
        for frame in _parse_frames(response.iter_lines()):
            frames.append(frame)
            if len(frames) == 1:
                # The stream is attached, so the run may now end.
                chat.provider.finish.set()
    return frames


def _wait_terminal(chat: ChatApp, run_id: str) -> None:
    store = RunStore(chat.settings.database_path)
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while time.monotonic() < deadline:
        run = store.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            return
        time.sleep(0.01)
    raise AssertionError("the run did not end")


def _settle(chat: ChatApp) -> None:
    """Wait in the server's loop for the run tasks and their pushes."""
    loop = chat.provider.loop
    assert loop is not None

    async def wait() -> None:
        await drain(cast("set[asyncio.Task[None]]", chat.app.state.run_tasks))
        await chat.notifier.wait_idle()

    asyncio.run_coroutine_threadsafe(wait(), loop).result(HANG_GUARD_SECONDS)


def _last_payload(chat: ChatApp) -> JsonObject:
    assert len(alerts(chat.sender.sent)) == 1
    [_, environment, _, payload] = alerts(chat.sender.sent)[0]
    assert environment == "sandbox"
    return payload


def test_a_finished_chat_reply_pushes_only_when_no_device_reads_the_run(tmp_path: Path) -> None:
    chat = _serve(tmp_path, GatedProvider(Done()))
    try:
        watched = _new_chat(chat)
        watched_run = _post(chat, watched, "hi")
        frames = _read_watched(chat, watched_run)
        assert [frame["type"] for frame in frames] == ["text_delta", "done"]

        unwatched = _new_chat(chat)
        unwatched_run = _post(chat, unwatched, "hi")
        _wait_terminal(chat, unwatched_run)
        _settle(chat)

        payload = _last_payload(chat)
        assert payload["kind"] == "run_finished"
        assert payload["run_id"] == unwatched_run
        assert payload["conversation_id"] == unwatched
        assert alert(payload) == {"body": REPLY}
        aps = cast(JsonObject, payload["aps"])
        assert aps["category"] == "RUN_FINISHED"
    finally:
        _stop(chat)


def test_a_failed_chat_reply_pushes_only_when_no_device_reads_the_run(tmp_path: Path) -> None:
    chat = _serve(tmp_path, GatedProvider(Error("transient", FAILURE)))
    try:
        watched = _new_chat(chat)
        watched_run = _post(chat, watched, "hi")
        frames = _read_watched(chat, watched_run)
        assert [frame["type"] for frame in frames] == ["text_delta", "error"]

        unwatched = _new_chat(chat)
        unwatched_run = _post(chat, unwatched, "hi")
        _wait_terminal(chat, unwatched_run)
        _settle(chat)

        payload = _last_payload(chat)
        assert payload["kind"] == "run_finished"
        assert payload["run_id"] == unwatched_run
        assert payload["conversation_id"] == unwatched
        assert alert(payload) == {"body": FAILURE}
        aps = cast(JsonObject, payload["aps"])
        assert aps["category"] == "RUN_FINISHED"
    finally:
        _stop(chat)
