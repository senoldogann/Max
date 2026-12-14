"""No served route lets a waiting, expired or revoked device through (task 520).

The test walks both apps (the Mac listener and the tailnet listener) as
the engine builds them, MCP endpoints included. Every route outside the
closed allowlist must depend on ``require_device`` and must refuse each
non-active token with the gate's exact answer. The accepted case runs once,
on one harmless route, because many routes restart the engine, start a run
or stream without end.
"""

import asyncio
import dataclasses
import json
import re
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.types import Message, Scope

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, MEMORY_MCP_PATH, LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.api import app as app_factory
from maxd.api.app import MemoryMaintenance, create_app_with_maintenance
from maxd.api.auth import WAITING, require_device
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.backups import BACKUP_DIR_NAME
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.memory.writer import MemoryWriter
from maxd.pairing.sessions import DeviceSessions
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.local_token import ensure_local_token
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.policy import PolicyStore
from maxd.store.tokens import PAIR_APPROVAL_SECONDS, Device
from support.route_walk import FoundRoute, reaches, walk_app
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
_INVALID = {"detail": "missing or invalid device token"}

#: The closed set of routes that do not use the device gate, each with its reason.
_ALLOWLIST: dict[tuple[str, str, str], str] = {
    ("app", "GET", "/v1/health"): "public liveness check",
    ("tailnet", "GET", "/v1/health"): "public liveness check",
    ("app", "POST", "/v1/pairing/exchange"): "public, rate limited: how a phone pairs",
    ("tailnet", "POST", "/v1/pairing/exchange"): "public, rate limited: how a phone pairs",
    ("app", "MCP", MCP_PATH): "run-token auth for the agent's tools, not a device route",
    ("app", "MCP", MEMORY_MCP_PATH): "run-token auth for memory tidy runs, not a device route",
    ("app", "WS", "/v1/live"): "authenticates in-band; covered by its own test below",
    ("tailnet", "WS", "/v1/live"): "authenticates in-band; covered by its own test below",
    (
        "app",
        "POST",
        "/hooks/{schedule_id}",
    ): "signed by the schedule's hook secret (test_hooks_api)",
    (
        "tailnet",
        "POST",
        "/hooks/{schedule_id}",
    ): "signed by the schedule's hook secret (test_hooks_api)",
}


class _Clock:
    """The engine's clock, fixed: the gate reads it through DeviceSessions.now."""

    def now(self) -> datetime:
        return _NOW

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


@dataclass(frozen=True, slots=True)
class _Engine:
    app: FastAPI
    tailnet: FastAPI
    store: DeviceTokenStore
    local: str
    active: str
    refused: dict[str, str]


def _engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Engine:
    """The production app shape: both listeners, both MCP endpoints, one token per status."""
    clock = _Clock()
    monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
    settings = Settings(data_dir=tmp_path)
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    app = create_app_with_maintenance(
        settings,
        ClaudeSubscriptionProvider(tmp_path / "not-started", tmp_path),
        LocalMcp(browser, ToolRegistry(()), RunTokens()),
        ApprovalBroker(ApprovalStore(settings.database_path), 10),
        MemoryMaintenance(
            MemoryConsolidation(
                tmp_path,
                files,
                PolicyStore(settings.database_path),
                COOLDOWN,
                MemoryWriter.production(
                    files,
                    MemoryHistoryStore(settings.database_path),
                    tmp_path / BACKUP_DIR_NAME,
                ),
            ),
            LocalMcp(browser, ToolRegistry(()), RunTokens()),
        ),
    )
    store = DeviceTokenStore(settings.database_path)
    local = ensure_local_token(store, tmp_path).read_text(encoding="utf-8").strip()
    revoked_token = store.create_device_token("Removed")
    removed = store.lookup(revoked_token)
    assert removed is not None and store.revoke(removed, removed.id, _NOW) == "revoked"
    window = timedelta(seconds=PAIR_APPROVAL_SECONDS)
    refused = {
        "waiting": store.create_pending("W", None, _NOW, PAIR_APPROVAL_SECONDS, None)[1],
        "at deadline": store.create_pending("D", None, _NOW - window, PAIR_APPROVAL_SECONDS, None)[
            1
        ],
        "expired": store.create_pending(
            "E", None, _NOW - window - timedelta(seconds=1), PAIR_APPROVAL_SECONDS, None
        )[1],
        "revoked": revoked_token,
    }
    tailnet = cast(FastAPI, app.state.tailnet_app)
    return _Engine(app, tailnet, store, local, store.create_device_token("Phone"), refused)


def _http(app: FastAPI) -> httpx.Client:
    return cast(httpx.Client, TestClient(app))


def _headers(token: str) -> dict[str, str]:
    return {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def _found(engine: _Engine) -> list[FoundRoute]:
    return walk_app("app", engine.app) + walk_app("tailnet", engine.tailnet)


def _key(route: FoundRoute) -> tuple[str, str, str]:
    return route.surface, route.method, route.path


def test_the_walk_reaches_every_place_routes_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shown complete: at least one route from each place that holds routes today."""
    found = _found(_engine(tmp_path, monkeypatch))
    places = {(route.surface, route.place, route.kind) for route in found}
    keys = {_key(route) for route in found}
    assert ("app", "GET", "/v1/devices") in keys  # the gated router
    assert ("app", "GET", "/v1/version") in keys  # the version router
    assert ("app", "top", "http") in places  # app.router directly
    assert ("tailnet", "included", "http") in places  # the tailnet app
    assert ("tailnet", "top", "websocket") in places
    assert ("app", "top", "mcp") in places
    assert set(_ALLOWLIST) <= keys, "an allowlisted route no longer exists"


def _path(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", template)


def test_every_other_route_refuses_a_device_that_is_not_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(tmp_path, monkeypatch)
    clients = {"app": _http(engine.app), "tailnet": _http(engine.tailnet)}
    probed = 0
    for route in _found(engine):
        if _key(route) in _ALLOWLIST:
            continue
        assert route.kind == "http", f"{_key(route)} is not HTTP and not allowlisted"
        assert isinstance(route.route, APIRoute)
        assert reaches(route.route.dependant, require_device), f"{_key(route)} has no gate"
        body: dict[str, str] | None = {} if route.method in {"POST", "PUT", "PATCH"} else None
        for status, token in engine.refused.items():
            answer = clients[route.surface].request(
                route.method, _path(route.path), headers=_headers(token), json=body
            )
            where = f"{_key(route)} with a {status} token"
            if status == "waiting":
                assert answer.status_code == 403, where
                assert answer.json() == {"detail": WAITING}, where
            else:
                assert answer.status_code == 401, where
                assert answer.json() == _INVALID, where
                assert answer.headers["www-authenticate"] == "Bearer", where
        probed += 1
    assert probed > 0


def test_an_active_device_passes_the_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _engine(tmp_path, monkeypatch)
    raw = [(b"authorization", f"Bearer {engine.active}".encode())]
    device = require_device(Request({"type": "http", "headers": raw, "app": engine.app}))
    assert device == engine.store.lookup(engine.active)
    for app in (engine.app, engine.tailnet):
        assert _http(app).get("/v1/devices", headers=_headers(engine.active)).status_code == 200


async def _live_exchange(app: FastAPI, token: str) -> list[Message]:
    """Run the real ASGI endpoint through client disconnect and await its cleanup."""
    scope: Scope = {
        "type": "websocket",
        "asgi": {"version": "3.0", "spec_version": "2.5"},
        "scheme": "ws",
        "path": "/v1/live",
        "root_path": "",
        "query_string": b"",
        "headers": [(b"x-max-api", b"3")],
        "subprotocols": [],
    }
    incoming = deque[Message](
        [
            {"type": "websocket.connect"},
            {"type": "websocket.receive", "text": json.dumps({"token": token})},
            {"type": "websocket.receive", "text": "{}"},
            {"type": "websocket.disconnect", "code": 1000},
        ]
    )
    outgoing: list[Message] = []

    async def receive() -> Message:
        assert incoming, "live endpoint read past client disconnect"
        return incoming.popleft()

    async def send(message: Message) -> None:
        outgoing.append(message)

    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await app(scope, receive, send)
    assert outgoing and outgoing[0]["type"] == "websocket.accept"
    return outgoing[1:]


def _assert_live_refused(app: FastAPI, token: str) -> None:
    assert asyncio.run(_live_exchange(app, token)) == [
        {"type": "websocket.close", "code": 4401, "reason": ""}
    ]


def test_live_socket_accepts_only_an_active_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 520: CI observed TestClient cancel the active socket during context exit.

    Wait for the real endpoint to finish processing disconnect instead of cancelling its
    task on exit. A non-active device must close before it can process the same control.
    """
    engine = _engine(tmp_path, monkeypatch)
    for app in (engine.app, engine.tailnet):
        for token in engine.refused.values():
            _assert_live_refused(app, token)
        _assert_live_refused(app, "unknown-device-token")

        (reply,) = asyncio.run(_live_exchange(app, engine.active))
        assert reply["type"] == "websocket.send"
        assert json.loads(reply["text"]) == {
            "error": (
                "expected watch browser, watch desktop, request key frame, stop, control, or input"
            )
        }


@dataclass(frozen=True, slots=True)
class _RevokedRowStore(DeviceTokenStore):
    """No query returns a revoked row as a Device today, so nothing else can show that the
    gate refuses one by its own ``revoked_at``. This stand-in hands it exactly one."""

    row: Device

    def lookup(self, token: str) -> Device | None:
        return self.row


def test_a_revoked_device_row_is_refused_by_its_own_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(tmp_path, monkeypatch)
    real = engine.store.lookup(engine.active)
    assert real is not None
    row = dataclasses.replace(real, revoked_at=_NOW.isoformat())
    sessions = cast(DeviceSessions, engine.app.state.device_sessions)
    sessions.store = _RevokedRowStore(engine.store.database_path, row)
    for app in (engine.app, engine.tailnet):
        answer = _http(app).get("/v1/devices", headers=_headers(engine.active))
        assert answer.status_code == 401 and answer.json() == _INVALID
        _assert_live_refused(app, engine.active)


def test_removing_a_waiting_device_still_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(tmp_path, monkeypatch)
    waiting = engine.store.lookup(engine.refused["waiting"])
    assert waiting is not None
    client = _http(engine.app)
    removed = client.delete(f"/v1/devices/{waiting.id}", headers=_headers(engine.local))
    assert removed.status_code == 204
    assert engine.store.lookup(engine.refused["waiting"]) is None
