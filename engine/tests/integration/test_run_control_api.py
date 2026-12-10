"""Integration test: the kill switch routes over real runs.

A provider that streams forever keeps a run in flight, so the test can list
it, stop it by id, and stop every run at once; a provider that ends at once
gives the 409 for a run that has already finished.
"""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.json_types import JsonObject
from maxd.providers.base import ChatMessage, Done, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore


class SlowProvider:
    """Streams a text delta every 20 ms and never finishes on its own."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str
    ) -> AsyncIterator[StreamEvent]:
        while True:
            yield TextDelta(text="tick")
            await asyncio.sleep(0.02)


class FastProvider:
    """Streams one delta and done."""

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta(text="Hello")
        yield Done()


def _client(
    tmp_path: Path, provider: SlowProvider | FastProvider
) -> tuple[Settings, httpx.Client, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"Authorization": f"Bearer {token}"}
    client = cast(httpx.Client, TestClient(app, headers=headers))
    return settings, client, headers


def _start_run(client: httpx.Client) -> str:
    created = client.post("/v1/conversations", json={})
    assert created.status_code == 201
    conversation_id = str(created.json()["id"])
    posted = client.post(f"/v1/conversations/{conversation_id}/messages", json={"text": "hi"})
    assert posted.status_code == 201
    return str(posted.json()["run_id"])


def _wait_status(settings: Settings, run_id: str, wanted: tuple[str, ...]) -> str:
    store = RunStore(settings.database_path)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        run = store.get_run(run_id)
        if run is not None and run.status in wanted:
            return run.status
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not reach {wanted}")


def _active_ids(client: httpx.Client) -> list[str]:
    response = client.get("/v1/runs/active")
    assert response.status_code == 200
    return [str(item["id"]) for item in cast(list[JsonObject], response.json())]


def test_list_active_runs_shows_the_started_run(tmp_path: Path) -> None:
    settings, client, _ = _client(tmp_path, SlowProvider())
    with client:
        run_id = _start_run(client)
        listed = client.get("/v1/runs/active")
        assert listed.status_code == 200
        items = cast(list[JsonObject], listed.json())
        by_id = {str(item["id"]): item for item in items}
        assert run_id in by_id
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None
        assert by_id[run_id]["conversation_id"] == run.conversation_id
        assert by_id[run_id]["schedule_id"] is None
        assert by_id[run_id]["created_at"] == run.created_at
        assert client.post(f"/v1/runs/{run_id}/stop").status_code == 204


def test_stop_one_run_ends_it_and_records_the_reason(tmp_path: Path) -> None:
    settings, client, _ = _client(tmp_path, SlowProvider())
    with client:
        run_id = _start_run(client)
        assert _wait_status(settings, run_id, ("running",)) == "running"

        assert client.post(f"/v1/runs/{run_id}/stop").status_code == 204
        assert _wait_status(settings, run_id, ("done", "error")) == "error"
        assert run_id not in _active_ids(client)

        error = RunStore(settings.database_path).terminal_error(run_id)
        assert error is not None
        assert error.code == "interrupted"
        assert client.post(f"/v1/runs/{run_id}/stop").status_code == 409


def test_stop_unknown_run_returns_404(tmp_path: Path) -> None:
    _, client, _ = _client(tmp_path, SlowProvider())
    with client:
        response = client.post("/v1/runs/missing/stop")
        assert response.status_code == 404
        assert response.json() == {"detail": "run not found"}


def test_stop_all_stops_every_run_and_is_safe_when_none_run(tmp_path: Path) -> None:
    settings, client, _ = _client(tmp_path, SlowProvider())
    with client:
        assert client.post("/v1/runs/stop").json() == {"stopped": []}

        first = _start_run(client)
        second = _start_run(client)
        assert set(_active_ids(client)) == {first, second}

        stopped = client.post("/v1/runs/stop")
        assert stopped.status_code == 200
        assert set(cast(list[str], stopped.json()["stopped"])) == {first, second}
        assert _active_ids(client) == []
        assert _wait_status(settings, first, ("error",)) == "error"
        assert _wait_status(settings, second, ("error",)) == "error"
        assert client.post("/v1/runs/stop").json() == {"stopped": []}


def test_stop_a_finished_run_returns_409(tmp_path: Path) -> None:
    settings, client, _ = _client(tmp_path, FastProvider())
    with client:
        run_id = _start_run(client)
        assert _wait_status(settings, run_id, ("done", "error")) == "done"
        response = client.post(f"/v1/runs/{run_id}/stop")
        assert response.status_code == 409
        assert response.json() == {"detail": "run is not running"}


def test_run_control_requires_the_device_token(tmp_path: Path) -> None:
    _, client, headers = _client(tmp_path, SlowProvider())
    with client:
        client.headers.pop("Authorization")
        assert client.get("/v1/runs/active").status_code == 401
        assert client.post("/v1/runs/missing/stop").status_code == 401
        assert client.post("/v1/runs/stop").status_code == 401
        client.headers.update(headers)
        assert client.get("/v1/runs/active").status_code == 200
