"""Task 659: feed prompt and Generate, found missing in task 267.
Pins the round trip and each refusal: no prompt, running, stop-all, shutdown."""

import asyncio
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.api import create_app
from maxd.api.app import create_app_with_approvals
from maxd.api.settings import RestartSignal
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.net.fetch import FetchAuthorizer
from maxd.providers.base import Done, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.run_resume import TurnProvider, headers, wait_for
from support.run_stop import TryEndGate
from support.waits import HANG_GUARD_SECONDS

PROMPT = "Summarise today's notes"


@contextmanager
def _client(
    tmp_path: Path, provider: TurnProvider
) -> Generator[tuple[Settings, httpx.Client, FastAPI]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    with cast(httpx.Client, TestClient(app, headers=headers(token))) as client:
        yield settings, client, app


@contextmanager
def _client_with_tools(
    tmp_path: Path, provider: TurnProvider
) -> Generator[tuple[Settings, httpx.Client, FastAPI]]:
    """An app whose runs hold tool access: a feed picture is fetched only under a gate."""
    settings = Settings(data_dir=tmp_path)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    mcp = LocalMcp(browser, ToolRegistry(()), RunTokens())
    app = create_app_with_approvals(settings, provider, mcp, broker)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    with cast(httpx.Client, TestClient(app, headers=headers(token))) as client:
        yield settings, client, app


def _set_prompt(client: httpx.Client) -> None:
    put = client.put("/v1/feed/prompt", json={"prompt": PROMPT})
    assert put.status_code == 200 and put.json()["prompt"] == PROMPT
    assert put.json()["updated_at"] is not None


def test_no_prompt_refuses_generate_until_one_is_set(tmp_path: Path) -> None:
    with _client(tmp_path, TurnProvider([])) as (_settings, client, _app):
        assert client.get("/v1/feed/prompt").json() == {"prompt": None, "updated_at": None}
        refused = client.post("/v1/feed/generate")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "feed_prompt_missing"
        assert client.put("/v1/feed/prompt", json={"prompt": "  "}).status_code == 422
        _set_prompt(client)
        assert client.get("/v1/feed/prompt").json()["prompt"] == PROMPT
        cleared = client.put("/v1/feed/prompt", json={"prompt": None})
        assert cleared.json() == {"prompt": None, "updated_at": None}
        assert client.post("/v1/feed/generate").status_code == 409


def test_generate_runs_the_prompt_and_the_post_lands_in_the_feed(tmp_path: Path) -> None:
    provider = TurnProvider([[TextDelta("Today in short."), Done()]])
    with _client(tmp_path, provider) as (settings, client, _app):
        version = client.get("/v1/version").json()
        assert version["api_version"] == 3 and "feed_generate" in version["features"]
        _set_prompt(client)
        created = client.post("/v1/feed/generate")
        assert created.status_code == 201
        run_id = created.json()["run_id"]
        runs = RunStore(settings.database_path)
        wait_for(lambda: (r := runs.get_run(run_id)) is not None and r.status == "done", "finish")
        history, _system = provider.calls[0]
        assert history[-1].text.endswith(PROMPT)
        assert "scheduled run firing now" in history[-1].text
        [item] = client.get("/v1/feed?limit=10").json()
        assert item["id"] == run_id
        assert item["schedule_id"] == ""
        assert item["title"] == PROMPT
        assert item["summary"] == "Today in short."
        assert item["status"] == "done"


def test_generate_stores_picture_from_cited_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = TurnProvider([[TextDelta("Today: https://example.com/a"), Done()]])
    seen: list[str] = []

    class _Pictures:
        @classmethod
        def on_this_mac(cls, _settings: Settings) -> "_Pictures":
            return cls()

        async def for_reply(self, reply: str, _authorize: FetchAuthorizer) -> str | None:
            seen.append(reply)
            return "media-1"

    monkeypatch.setattr("maxd.api.run_feed_picture.FeedPictures", _Pictures)
    with _client_with_tools(tmp_path, provider) as (settings, client, _app):
        _set_prompt(client)
        run_id = client.post("/v1/feed/generate").json()["run_id"]
        runs = RunStore(settings.database_path)
        wait_for(lambda: (r := runs.get_run(run_id)) is not None and r.status == "done", "finish")
        [item] = client.get("/v1/feed?limit=10").json()
        assert item["picture_id"] == "media-1"
        assert seen == ["Today: https://example.com/a"]


def test_web_browsing_block_fetches_no_feed_picture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetched: list[str] = []

    class _Pictures:
        @classmethod
        def on_this_mac(cls, _settings: Settings) -> "_Pictures":
            return cls()

        async def for_reply(self, reply: str, authorize: FetchAuthorizer) -> str | None:
            if not await authorize("https://example.com/a"):
                return None
            fetched.append(reply)
            return "media-1"

    monkeypatch.setattr("maxd.api.run_feed_picture.FeedPictures", _Pictures)
    provider = TurnProvider([[TextDelta("Today: https://example.com/a"), Done()]])
    with _client_with_tools(tmp_path, provider) as (settings, client, _app):
        store = PolicyStore(settings.database_path)
        store.patch("web_browsing", "block", store.read().revision)
        _set_prompt(client)
        run_id = client.post("/v1/feed/generate").json()["run_id"]
        runs = RunStore(settings.database_path)
        wait_for(lambda: (r := runs.get_run(run_id)) is not None and r.status == "done", "finish")
        [item] = client.get("/v1/feed?limit=10").json()
        assert fetched == []
        assert item.get("picture_id") is None


def test_stop_cancels_a_pending_feed_picture_and_finalizes_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, cancelled = threading.Event(), threading.Event()

    class _Pictures:
        @classmethod
        def on_this_mac(cls, _settings: Settings) -> "_Pictures":
            return cls()

        async def for_reply(self, _reply: str, _authorize: FetchAuthorizer) -> str | None:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
            return "media-1"

    monkeypatch.setattr("maxd.api.run_feed_picture.FeedPictures", _Pictures)
    provider = TurnProvider([[TextDelta("Today: https://example.com/a"), Done()]])
    with _client_with_tools(tmp_path, provider) as (settings, client, _app):
        _set_prompt(client)
        run_id = client.post("/v1/feed/generate").json()["run_id"]
        assert started.wait(timeout=HANG_GUARD_SECONDS)
        assert client.post(f"/v1/runs/{run_id}/stop").status_code == 204
        assert cancelled.wait(timeout=HANG_GUARD_SECONDS)
        runs = RunStore(settings.database_path)
        wait_for(
            lambda: (r := runs.get_run(run_id)) is not None and r.status != "running", "finish"
        )
        [item] = client.get("/v1/feed?limit=10").json()
        assert item["status"] == "interrupted"
        assert item.get("picture_id") is None


def test_second_generate_is_refused_while_one_is_running(tmp_path: Path) -> None:
    provider = TurnProvider([None])  # hangs until stopped
    with _client(tmp_path, provider) as (_settings, client, _app):
        _set_prompt(client)
        run_id = client.post("/v1/feed/generate").json()["run_id"]
        wait_for(lambda: bool(provider.calls), "provider start")
        refused = client.post("/v1/feed/generate")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "feed_generate_running"
        assert refused.json()["detail"]["run_id"] == run_id
        assert client.post(f"/v1/runs/{run_id}/stop").status_code == 204
        [item] = client.get("/v1/feed?limit=10").json()
        assert item["id"] == run_id
        assert item["status"] == "interrupted"


def test_generate_is_refused_during_stop_all_which_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = TurnProvider([None])
    with _client(tmp_path, provider) as (_settings, client, _app):
        _set_prompt(client)
        run_id = client.post("/v1/feed/generate").json()["run_id"]
        wait_for(lambda: bool(provider.calls), "provider start")
        # Hold the terminal write inside stop-everything: pause stays up.
        gate = TryEndGate(monkeypatch, run_id, 0)
        stopped: list[httpx.Response] = []
        thread = threading.Thread(
            target=lambda: stopped.append(client.post("/v1/runs/stop")), daemon=True
        )
        thread.start()
        assert gate.entered.wait(timeout=HANG_GUARD_SECONDS)
        refused = client.post("/v1/feed/generate")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "feed_generate_stopping"
        gate.release.set()
        thread.join(timeout=HANG_GUARD_SECONDS)
        assert stopped[0].json()["stopped"] == [run_id]
        [item] = client.get("/v1/feed?limit=10").json()
        assert item["status"] == "interrupted"


def test_generate_and_prompt_write_are_refused_once_shutdown_begins(tmp_path: Path) -> None:
    with _client(tmp_path, TurnProvider([])) as (settings, client, app):
        _set_prompt(client)
        signal = cast(RestartSignal, app.state.restart_signal)
        signal.attach(lambda: None)
        signal.request()  # begin_closing, as a settings restart does
        refused = client.post("/v1/feed/generate")
        assert refused.status_code == 503
        assert refused.json()["detail"] == "engine is stopping"
        assert client.put("/v1/feed/prompt", json={"prompt": "late"}).status_code == 503
        assert RunStore(settings.database_path).list_in_flight() == []
