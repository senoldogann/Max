"""Provider model lists and ``GET /v1/providers/{provider_id}/models`` (task 629)."""

import asyncio
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd import provider_models
from maxd.api import create_app
from maxd.api import providers as api_providers
from maxd.provider_models import (
    CLAUDE_MODELS,
    ModelOption,
    ProviderModelsUnavailable,
)
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

_CLAUDE = "claude-subscription"
_GO = "opencode-go"


def _auth(tmp_path: Path) -> tuple[httpx.Client, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture phone")
    client = cast(httpx.Client, TestClient(create_app(settings, None)))
    return client, {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def test_the_go_fetch_sends_the_key_parses_models_and_names_failures() -> None:
    seen: list[httpx.Request] = []

    def ok(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        rows = [
            {"id": "glm-5.3-flash"},
            {"id": "claude-opus-4-6", "display_name": "Opus"},
            {"id": ""},
        ]
        return httpx.Response(200, json={"data": rows})

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="down")

    async def fetch(handler: object) -> list[tuple[str, str, str]] | None:
        transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport) as client:
            try:
                models = await provider_models.opencode_go_models(client, "k")
                return [(m.id, m.display_name, m.hint) for m in models]
            except ProviderModelsUnavailable as error:
                assert _GO in str(error)
                return None

    assert asyncio.run(fetch(ok)) == [
        ("glm-5.3-flash", "glm-5.3-flash", "fastest"),
        ("claude-opus-4-6", "Opus", "strongest"),
    ]
    assert seen[-1].headers["authorization"] == "Bearer k"
    assert asyncio.run(fetch(down)) is None


def test_the_route_guards_and_lists_the_pinned_claude_table(tmp_path: Path) -> None:
    hints = {m.id: m.hint for m in CLAUDE_MODELS}
    assert hints == {"opus": "strongest", "sonnet": "balanced", "haiku": "fastest"}
    assert "xhigh" in CLAUDE_MODELS[0].efforts and "xhigh" not in CLAUDE_MODELS[2].efforts
    client, auth = _auth(tmp_path)
    anonymous = cast(httpx.Client, TestClient(create_app(Settings(data_dir=tmp_path / "x"), None)))
    assert anonymous.get(f"/v1/providers/{_CLAUDE}/models").status_code == 401
    assert "provider_models" in client.get("/v1/version", headers=auth).json()["features"]
    answer = client.get(f"/v1/providers/{_CLAUDE}/models", headers=auth)
    assert answer.status_code == 200
    [opus] = answer.json()[:1]
    assert (opus["id"], opus["display_name"], opus["hint"]) == ("opus", "Opus", "strongest")
    assert opus["efforts"] == ["default", "low", "medium", "high", "xhigh", "max"]


def test_the_go_route_caches_refreshes_and_answers_502(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api_providers, "_cache", {})
    calls: list[str] = []

    async def fake(client: object, key: str) -> tuple[ModelOption, ...]:
        calls.append(key)
        return (ModelOption("glm-5.3-flash", "GLM 5.3 Flash", ("default", "low"), "fastest"),)

    monkeypatch.setattr(provider_models, "opencode_go_models", fake)
    monkeypatch.setenv("MAX_OPENCODE_GO_KEY", "test-key")
    client, auth = _auth(tmp_path)
    first = client.get(f"/v1/providers/{_GO}/models", headers=auth)
    second = client.get(f"/v1/providers/{_GO}/models", headers=auth)
    assert first.status_code == second.status_code == 200
    assert calls == ["test-key"]
    refreshed = client.get(f"/v1/providers/{_GO}/models?refresh=true", headers=auth)
    assert refreshed.status_code == 200 and calls == ["test-key", "test-key"]

    async def unreachable(client: object, key: str) -> tuple[ModelOption, ...]:
        raise ProviderModelsUnavailable(_GO, "ConnectError")

    monkeypatch.setattr(provider_models, "opencode_go_models", unreachable)
    answer = client.get(f"/v1/providers/{_GO}/models?refresh=true", headers=auth)
    assert answer.status_code == 502 and _GO in answer.json()["detail"]
