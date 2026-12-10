"""The listener's request records contain only low-cardinality metadata."""

import asyncio
import json
import logging
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import HTTPException

from maxd.api import create_app
from maxd.api.listeners import Listeners
from maxd.json_logging import configure_logging
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore


def _snapshot(path: Path) -> list[dict[str, object]]:
    return [
        cast("dict[str, object]", json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _request_records(records: list[dict[str, object]]) -> list[dict[str, object]]:
    return [record for record in records if record["message"] == "http_request"]


def test_request_logs_are_selective_and_safe_on_both_listeners(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.from_env(
        {"MAX_LOG_DIR": str(tmp_path / "logs"), "MAX_DATA_DIR": str(tmp_path)}
    )
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    conversation = ConversationStore(settings.database_path).create_conversation("Original")
    headers = {"Authorization": f"Bearer {token}"}
    listener = Listeners(app, app.state.tailnet_app, settings.tailnet_port)

    @app.get("/fixture/failure/{value}")
    async def failure(value: str) -> None:
        raise HTTPException(503, detail=value)

    @app.get("/fixture/exception/{value}")
    async def exception(value: str) -> None:
        raise RuntimeError(value)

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
            assert _snapshot(settings.log_dir / "maxd.log") == []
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

    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    monkeypatch.setattr(logging.getLogger("httpx"), "disabled", True)
    configure_logging(logging.INFO, settings.log_dir)
    try:
        asyncio.run(scenario())
        records = _snapshot(settings.log_dir / "maxd.log")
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


_WRONG = {"Authorization": "Bearer private-wrong-token"}
