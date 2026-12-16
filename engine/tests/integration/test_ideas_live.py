"""Opt-in live generation using synthetic input only; lead runs it on the Mac."""

import os
import shutil
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

_CLAUDE = shutil.which("claude")
_LIVE = os.environ.get("MAX_RUN_IDEAS_LIVE") == "1"


@pytest.mark.live
@pytest.mark.skipif(
    not _LIVE or _CLAUDE is None, reason="opt-in with MAX_RUN_IDEAS_LIVE=1 and Claude"
)
def test_real_provider_generates_a_valid_idea_batch(tmp_path: Path) -> None:
    assert _CLAUDE is not None
    provider = ClaudeSubscriptionProvider(executable=Path(_CLAUDE), cwd=tmp_path)
    settings = Settings(data_dir=tmp_path)

    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("temporary")
    client = cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )
    with client:
        _ = (tmp_path / "MEMORY.md").write_text(
            "The owner wants to try baking and plan a weekend walk.", encoding="utf-8"
        )
        start = client.post("/v1/ideas/refresh")
        assert start.status_code == 202
        key = start.json()["run_id"]
        finished = client.get(f"/v1/runs/{key}/events")
        assert "event: done" in finished.text
        assert 3 <= len(client.get("/v1/ideas").json()) <= 5
