from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app, routes
from maxd.build import ENGINE_BUILD_FILE, InvalidEngineBuild, read_engine_build
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

BUILD = "0123456789abcdef" * 4


def _reported_build(tmp_path: Path) -> object:
    settings = Settings(data_dir=tmp_path / "data")
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    with TestClient(app) as client:
        response = cast(httpx.Client, client).get(
            "/v1/version", headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == 200
    return cast(dict[str, object], response.json())["engine_build"]


def test_version_reports_the_installed_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "build-id"
    path.write_text(f"{BUILD}\n", encoding="utf-8")
    monkeypatch.setattr(routes, "ENGINE_BUILD_FILE", path)
    assert _reported_build(tmp_path) == BUILD


def test_version_reports_null_without_a_build_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "ENGINE_BUILD_FILE", tmp_path / "build-id")
    assert _reported_build(tmp_path) is None


def test_build_id_is_read_and_trimmed(tmp_path: Path) -> None:
    path = tmp_path / "build-id"
    path.write_text(f"{BUILD}\n", encoding="utf-8")
    assert read_engine_build(path) == BUILD


def test_missing_build_id_is_none(tmp_path: Path) -> None:
    assert read_engine_build(tmp_path / "build-id") is None


def test_development_checkout_has_no_build_id() -> None:
    assert read_engine_build(ENGINE_BUILD_FILE) is None


@pytest.mark.parametrize("content", ["", "0.1.0", BUILD.upper(), BUILD + "0"])
def test_malformed_build_id_is_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "build-id"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(InvalidEngineBuild):
        read_engine_build(path)
