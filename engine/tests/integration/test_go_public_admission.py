"""Task 374 production admission keeps old conversation and private inputs local."""

import asyncio
from pathlib import Path
from typing import cast

import httpx
import pytest

from maxd.api.app import create_app
from maxd.net.fetch import WebFetcher
from maxd.providers.opencode_go import OpenCodeGo
from maxd.providers.secrets import Secrets
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.policy import PolicyStore
from support.approval_fixture import device_client
from support.go_wire import GARDEN_QUERY, GardenWire
from support.waits import HANG_GUARD_SECONDS

_SECRET = "private fixture marker must never be in a Go request"


def test_public_go_factory_sends_only_current_message_and_public_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path, provider="opencode-go")
        wire = GardenWire()
        async with (
            asyncio.timeout(HANG_GUARD_SECONDS),
            httpx.AsyncClient(transport=httpx.MockTransport(wire.intercept)) as remote,
        ):
            go = OpenCodeGo(remote, Secrets({"MAX_OPENCODE_GO_KEY": "fake-key"}, None), "fake", ())
            app = create_app(settings, go)
            policy = PolicyStore(settings.database_path)
            policy.patch("web_browsing", "block", policy.read().revision)
            store = ConversationStore(settings.database_path)
            chat = store.create_conversation(_SECRET)
            store.add_message(chat.id, "assistant", _SECRET)
            device = DeviceTokenStore(settings.database_path).create_device_token("fixture")
            async with app.router.lifespan_context(app), device_client(app, device) as client:
                (tmp_path / "SOUL.md").write_text(_SECRET)
                (tmp_path / "MEMORY.md").write_text(_SECRET)
                response = await client.post(
                    f"/v1/conversations/{chat.id}/messages",
                    json={
                        "text": GARDEN_QUERY,
                    },
                )
                response.raise_for_status()
                run_id = cast(str, response.json()["run_id"])
                while (record := RunStore(settings.database_path).get_run(run_id)) is not None:
                    if record.status in {"done", "error"}:
                        break
                    await asyncio.sleep(0)
                assert record is not None and record.status == "done"
                assert len(wire.bodies) == 2
                assert all(_SECRET not in body for body in wire.bodies)
                assert GARDEN_QUERY in wire.bodies[0]
                first = httpx.Response(200, content=wire.bodies[0]).json()
                assert [message["role"] for message in first["messages"]] == ["system", "user"]
                assert [tool["function"]["name"] for tool in first["tools"]] == [
                    "web_search",
                    "web_fetch",
                ]
                assert "Blocked by permissions" in wire.bodies[1]
                next_turn = "Different current request"
                response = await client.post(
                    f"/v1/conversations/{chat.id}/messages", json={"text": next_turn}
                )
                response.raise_for_status()
                while len(wire.bodies) < 3:
                    await asyncio.sleep(0)
                assert next_turn in wire.bodies[2]
                assert GARDEN_QUERY not in wire.bodies[2]
                assert "public-read" not in wire.bodies[2]
                assert _SECRET not in wire.bodies[2]
                assert (await client.post("/mcp", json={})).status_code == 404

    async def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Blocked public fixture must never touch a web target")

    monkeypatch.setattr(WebFetcher, "get", forbidden)
    asyncio.run(scenario())
