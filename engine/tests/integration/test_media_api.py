"""The card picture route: stored bytes, their type, and a missing id (task 626).

The app reads a picture by the media id on the card and never the
third-party address, so the route serves what the engine stored and nothing
else; an unknown or vanished id answers 404, as an unknown attachment does.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.media import MediaStore

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def client(tmp_path: Path) -> httpx.Client:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    return cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )


def test_a_stored_picture_is_served_with_its_type(tmp_path: Path, client: httpx.Client) -> None:
    store = MediaStore(Settings(data_dir=tmp_path).database_path, tmp_path / "artifacts" / "media")
    key = store.save("https://shop.example/shoe.png", _PNG, "image/png", datetime.now(UTC))
    with client:
        response = client.get(f"/v1/media/{key}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, max-age=86400"
    assert response.content == _PNG


def test_an_unknown_or_vanished_picture_is_a_404(tmp_path: Path, client: httpx.Client) -> None:
    store = MediaStore(Settings(data_dir=tmp_path).database_path, tmp_path / "artifacts" / "media")
    key = store.save("https://shop.example/shoe.png", _PNG, "image/png", datetime.now(UTC))
    record = store.get(key)
    assert record is not None
    store.path(record).unlink()
    with client:
        assert client.get(f"/v1/media/{key}").status_code == 404
        assert client.get(f"/v1/media/{'0' * 64}").status_code == 404
