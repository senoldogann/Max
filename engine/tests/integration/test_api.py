"""Integration test: the real app under uvicorn on a free port."""

import socket
import threading
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import cast

import httpx
import uvicorn
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from maxd import __version__
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.api import create_app
from maxd.api.app import create_app_with_mcp
from maxd.api.auth import API_VERSION
from maxd.api.message_attachments import attachment_limits
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token
from support.waits import HANG_GUARD_SECONDS


def test_health_version_and_auth(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = cast(tuple[str, int], sock.getsockname())[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}", timeout=HANG_GUARD_SECONDS, trust_env=False
    )
    try:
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

        assert health.json() == {"status": "ok"}

        unauthenticated = client.get("/v1/version", timeout=HANG_GUARD_SECONDS)
        assert unauthenticated.status_code == 401
        assert unauthenticated.json() == {"detail": "missing or invalid device token"}

        wrong_token = client.get(
            "/v1/version",
            headers={"X-Max-API": str(API_VERSION), "Authorization": "Bearer wrong"},
            timeout=HANG_GUARD_SECONDS,
        )
        assert wrong_token.status_code == 401

        version = client.get(
            "/v1/version",
            headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            timeout=HANG_GUARD_SECONDS,
        )
        assert version.status_code == 200
        assert version.json() == {
            "api_version": API_VERSION,
            "engine_version": __version__,
            # A development checkout has no build-id file.
            "engine_build": None,
            "chat_queue": True,
            # No APNs settings in this test, so no pushes from this Mac.
            "push_available": False,
            "push_notifier_running": False,
            "identity_file": True,
            # The optional route families this engine serves; an app hides a
            # feature its engine does not list.
            "features": [
                "message_edit",
                "attachments",
                "conversation_change",
                "conversation_pinning",
                "schedule_home_chat",
                "claude_model_choice",
                "claude_choice_phone",
                "live_remote_input",
                "browser_profiles",
                "chrome_sign_in_import",
                "scheduler_hold",
                "daily_idea_notifications",
                "card_media",
                "data_export",
                "run_resume",
                "activity_run_steps",
                "run_artifacts",
                "permission_request",
                "permission_request_all",
                "library",
                "library_metadata",
                "library_thumbnails",
                "push_preferences",
                "memory_changes",
                "turn_location",
                "chrome_history",
                "provider_models",
                "feed_generate",
                "message_drafts",
                "schedule_run_now",
                "needs_you",
                "live_activity",
                "never_ask",
                "schedule_run_now",
                "report_metrics",
            ],
            # The limits the attachments feature enforces, from one place.
            "attachment_limits": attachment_limits().model_dump(),
            "goal_hierarchy": True,
            "reply_to": True,
            "message_source": True,
            "always_allow_site": True,
            "schedule_create_id": True,
        }
    finally:
        client.close()
        server.should_exit = True
        thread.join(timeout=HANG_GUARD_SECONDS)


def test_api_header_gates_protected_routes_only(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    tokens = RunTokens()
    mcp = LocalMcp(browser, ToolRegistry(()), tokens)
    app = create_app_with_mcp(settings, _NullProvider(), mcp)
    store = DeviceTokenStore(settings.database_path)
    token = store.create_device_token("phone")
    local = ensure_local_token(store, tmp_path).read_text(encoding="utf-8").strip()
    auth = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        http = cast(httpx.Client, client)
        # Version discovery: header-exempt, still device-authenticated.
        assert http.get("/v1/version").status_code == 401
        version = http.get("/v1/version", headers=auth)
        assert version.status_code == 200 and version.json()["api_version"] == API_VERSION
        wrong = http.get("/v1/version", headers={**auth, "X-Max-API": str(API_VERSION - 1)})
        assert wrong.status_code == 200
        # Protected routes require exactly the current API version.
        for headers in (
            auth,
            {**auth, "X-Max-API": str(API_VERSION - 1)},
            {**auth, "X-Max-API": "03"},
        ):
            refused = http.get("/v1/conversations", headers=headers)
            assert refused.status_code == 426
            assert refused.json()["detail"]["code"] == "api_version_mismatch"
            assert "Update Max" in refused.json()["detail"]["error"]
            assert refused.json()["detail"]["api_version"] == API_VERSION
        # A newer app names the Mac as the side to update (task 365);
        # an unparseable value keeps the app-too-old sentence.
        newer = http.get("/v1/conversations", headers={**auth, "X-Max-API": str(API_VERSION + 1)})
        assert newer.status_code == 426
        assert "Update Max on the Mac" in newer.json()["detail"]["error"]
        garbage = http.get("/v1/conversations", headers={**auth, "X-Max-API": "four"})
        assert garbage.status_code == 426
        assert "too old" in garbage.json()["detail"]["error"]
        ok = http.get("/v1/conversations", headers={**auth, "X-Max-API": str(API_VERSION)})
        assert ok.status_code == 200
        # SSE streams are protected routes too.
        stream = http.get("/v1/runs/any-run/events", headers=auth)
        assert stream.status_code == 426
        # Pairing exchange (pre-auth) and local pairing routes are exempt.
        exchange = http.post(
            "/v1/pairing/exchange", json={"code": "000000", "device_name": "phone"}
        )
        assert exchange.status_code != 426
        pending = http.get("/v1/pairing/pending", headers={"Authorization": f"Bearer {local}"})
        assert pending.status_code == 200
        # Run-token MCP transport is a separate trust boundary.
        run_token = tokens.mint(
            RunContext("run", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        mcp_response = http.post(
            MCP_PATH,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": f"Bearer {run_token}"},
        )
        assert mcp_response.status_code != 426
        # The tailnet listener mounts the same protected router.
        with TestClient(app.state.tailnet_app) as tailnet:
            tailnet_http = cast(httpx.Client, tailnet)
            assert tailnet_http.get("/v1/version", headers=auth).status_code == 200
            assert tailnet_http.get("/v1/conversations", headers=auth).status_code == 426
        # The live-view WebSocket carries the same code and closes 4426.
        with client.websocket_connect("/v1/live") as websocket:
            message = websocket.receive_json()
            assert message["code"] == "api_version_mismatch"
            assert message["api_version"] == API_VERSION
            try:
                websocket.receive_json()
                raise AssertionError("socket stayed open")
            except WebSocketDisconnect as disconnect:
                assert disconnect.code == 4426


class _NullProvider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncGenerator[StreamEvent]:
        yield Done()
