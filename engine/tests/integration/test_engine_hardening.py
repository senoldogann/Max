"""Startup tightens data-dir modes; one message is capped at 100000 characters."""

import stat
import uuid
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.app import MAX_MESSAGE_TEXT_LENGTH
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _client(tmp_path: Path) -> httpx.Client:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )


def test_startup_tightens_an_existing_data_dir(tmp_path: Path) -> None:
    for name in ("SOUL.md", "MEMORY.md", "maxd.sqlite3"):
        path = tmp_path / name
        path.write_text("owner text\n" if name.endswith(".md") else "", encoding="utf-8")
        path.chmod(0o644)
    tmp_path.chmod(0o755)

    _client(tmp_path)

    assert _mode(tmp_path) == 0o700
    for name in ("SOUL.md", "MEMORY.md", "maxd.sqlite3"):
        assert _mode(tmp_path / name) == 0o600
    assert (tmp_path / "SOUL.md").read_text(encoding="utf-8") == "owner text\n"


def test_message_text_over_the_cap_is_422(tmp_path: Path) -> None:
    client = _client(tmp_path)
    over = "x" * (MAX_MESSAGE_TEXT_LENGTH + 1)
    at_cap = "x" * MAX_MESSAGE_TEXT_LENGTH
    with client:
        posted = client.post("/v1/conversations/missing/messages", json={"text": over})
        put = client.put(f"/v1/conversations/missing/messages/{uuid.uuid4()}", json={"text": over})
        accepted = client.post("/v1/conversations/missing/messages", json={"text": at_cap})
    assert posted.status_code == 422
    assert put.status_code == 422
    # At the cap validation passes; the conversation simply does not exist.
    assert accepted.status_code == 404
