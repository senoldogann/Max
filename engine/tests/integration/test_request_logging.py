"""The listener's request records contain only low-cardinality metadata."""

import asyncio
import json
import logging
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import HTTPException, Response
from starlette.types import Receive, Scope, Send

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, MEMORY_MCP_PATH, LocalMcp
from maxd.agent.tools.registry import ToolRegistry
from maxd.api import create_app
from maxd.api.app import MemoryMaintenance, create_app_with_maintenance
from maxd.api.auth import API_VERSION
from maxd.api.listeners import Listeners
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.json_logging import configure_logging
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.backups import BACKUP_DIR_NAME
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.memory.writer import MemoryWriter
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.policy import PolicyStore
from support.waits import HANG_GUARD_SECONDS


def _snapshot(path: Path) -> list[dict[str, object]]:
    return [
        cast("dict[str, object]", json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _request_records(records: list[dict[str, object]]) -> list[dict[str, object]]:
    return [record for record in records if record["message"] == "http_request"]


@contextmanager
def _locked(*handlers: logging.Handler) -> Generator[None]:
    """Hold handler locks (in the given order) for one atomic read."""
    for handler in handlers:
        handler.acquire()
    try:
        yield
    finally:
        for handler in reversed(handlers):
            handler.release()


class _RequestRecords(logging.Handler):
    """Counts ``http_request`` records as they pass the root handlers.

    Appended after the stdout and file handlers, so when ``done`` is set
    the expected records are already written to both sinks. The test waits
    on this event instead of assuming the sinks are settled the moment the
    last response returns: another thread in the same xdist worker can
    still log through the root handlers, and reading the file and then
    stdout without the handler locks compares two different instants (or
    tears a line another thread is mid-emit on), which is how this test
    flaked in landq (task 825).
    """

    def __init__(self, expected: int) -> None:
        super().__init__()
        self._expected = expected
        self._seen = 0
        self.done = threading.Event()

    def emit(self, record: logging.LogRecord) -> None:
        if record.msg == "http_request":
            self._seen += 1
            if self._seen >= self._expected:
                self.done.set()


def test_request_logs_are_selective_and_safe_on_both_listeners(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.from_env(
        {"MAX_LOG_DIR": str(tmp_path / "logs"), "MAX_DATA_DIR": str(tmp_path)}
    )
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    conversation = ConversationStore(settings.database_path).create_conversation("Original")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    listener = Listeners(app, app.state.tailnet_app, settings.tailnet_port)

    @app.get("/fixture/failure/{value}")
    async def failure(value: str) -> None:
        raise HTTPException(503, detail=value)

    @app.get("/fixture/exception/{value}")
    async def exception(value: str) -> None:
        raise RuntimeError(value)

    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    monkeypatch.setattr(logging.getLogger("httpx"), "disabled", True)
    configure_logging(logging.INFO, settings.log_dir)
    stdout_handler, file_handler = root.handlers
    waiter = _RequestRecords(5)
    root.addHandler(waiter)
    log_path = settings.log_dir / "maxd.log"

    def snapshot() -> list[dict[str, object]]:
        with _locked(file_handler):
            file_handler.flush()
            return _snapshot(log_path)

    async def scenario() -> None:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=listener, raise_app_exceptions=False),
                base_url=f"http://127.0.0.1:{settings.port}",
            ) as mac,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=listener),
                base_url=f"http://127.0.0.1:{settings.tailnet_port}",
            ) as phone,
        ):
            assert (
                await mac.get("/v1/approvals?status=pending", headers=headers)
            ).status_code == 200
            assert (await phone.get("/v1/approvals", headers=headers)).status_code == 200
            assert (await phone.get("/v1/approvals", headers=_WRONG)).status_code == 401
            assert snapshot() == []
            result = await phone.patch(
                f"/v1/conversations/{conversation.id}?q=private-query",
                json={"title": "private-body"},
                headers=headers,
            )
            assert result.status_code == 200
            assert (await mac.post("/v1/conversations", json={}, headers=_WRONG)).status_code == 401
            assert (await mac.post("/private-unmatched", headers=headers)).status_code == 404
            assert (await mac.get("/fixture/failure/private-id")).status_code == 503
            assert (await mac.get("/fixture/exception/private-exception")).status_code == 500

    try:
        asyncio.run(scenario())
        assert waiter.done.wait(HANG_GUARD_SECONDS), (
            "the fifth http_request record never reached both log sinks"
        )
        # One instant for both sinks: holding both handler locks keeps a
        # concurrent emitter out while the file and stdout are read.
        with _locked(stdout_handler, file_handler):
            stdout_handler.flush()
            file_handler.flush()
            records = _snapshot(log_path)
            output = capsys.readouterr()
        assert output.err == ""
        assert [json.loads(line) for line in output.out.splitlines()] == records
        requests = _request_records(records)
        assert [(r["level"], r["method"], r["path"], r["status"]) for r in requests] == [
            ("info", "PATCH", "/v1/conversations/{conversation_id}", 200),
            ("info", "POST", "/v1/conversations", 401),
            ("info", "POST", "<unmatched>", 404),
            ("warning", "GET", "/fixture/failure/{value}", 503),
            ("warning", "GET", "/fixture/exception/{value}", 500),
        ]
        for record in requests:
            assert isinstance(record.get("duration_ms"), int | float)
            assert cast("float", record["duration_ms"]) >= 0
            assert set(record) == {
                "timestamp",
                "level",
                "logger",
                "message",
                "method",
                "path",
                "status",
                "duration_ms",
            }
        for private in (token, conversation.id, "private-", "Authorization"):
            assert private not in output.out
    finally:
        for handler in root.handlers:
            handler.close()
        root.handlers = handlers
        root.setLevel(level)


_WRONG = {"X-Max-API": str(API_VERSION), "Authorization": "Bearer private-wrong-token"}


def test_only_mcp_server_errors_write_access_records(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path)
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    tools = LocalMcp(browser, ToolRegistry(()), RunTokens())
    tidy = LocalMcp(browser, ToolRegistry(()), RunTokens())
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    app = create_app_with_maintenance(
        settings,
        ClaudeSubscriptionProvider(tmp_path / "not-started", tmp_path),
        tools,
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
            tidy,
        ),
    )
    listener = Listeners(app, app.state.tailnet_app, settings.tailnet_port)
    caplog.set_level(logging.INFO, logger="maxd.api.listeners")

    async def unavailable(scope: Scope, receive: Receive, send: Send) -> None:
        await Response(status_code=503)(scope, receive, send)

    async def scenario() -> None:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=listener),
                base_url=f"http://127.0.0.1:{settings.port}",
            ) as client,
        ):
            for path, endpoint in ((MCP_PATH, tools), (MEMORY_MCP_PATH, tidy)):
                token = endpoint.tokens.mint(
                    RunContext(
                        "fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)
                    )
                )
                headers = {
                    "X-Max-API": str(API_VERSION),
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json, text/event-stream",
                }
                ready = await client.post(
                    path, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers
                )
                assert ready.status_code == 200 and ready.json()["result"]["tools"] == []
                assert (await client.post(path, headers=_WRONG)).status_code == 401
                monkeypatch.setattr(endpoint.sessions, "handle_request", unavailable)
                assert (await client.post(path, headers=headers)).status_code == 503
                # A path only logs as a transport on the listener where it is registered.
                absent = await client.post(f"http://127.0.0.1:{settings.tailnet_port}{path}")
                assert absent.status_code == 404

    asyncio.run(scenario())
    requests = [
        cast("dict[str, object]", record.__dict__)
        for record in caplog.records
        if record.msg == "http_request"
    ]
    assert [(r["levelname"], r["path"], r["status"]) for r in requests] == [
        ("WARNING", MCP_PATH, 503),
        ("INFO", "<unmatched>", 404),
        ("WARNING", MEMORY_MCP_PATH, 503),
        ("INFO", "<unmatched>", 404),
    ]
