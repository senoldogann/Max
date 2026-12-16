"""Integration test: each run's system prompt carries the current SOUL.md.

A fake provider records the system prompt of every run. The owner edits
SOUL.md between two runs through the real API; the second run must see the
edited text, proving the files are read per run, not once at startup.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore


class _RecordingProvider:
    def __init__(self) -> None:
        self.system_prompts: list[str] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.system_prompts.append(system_prompt)
        yield TextDelta(text="ok")
        yield Done()


async def _wait_for_run(settings: Settings, run_id: str) -> None:
    store = RunStore(settings.database_path)
    for _ in range(200):
        run = store.get_run(run_id)
        if run is not None and run.status in ("done", "error"):
            assert run.status == "done"
            return
        await asyncio.sleep(0.01)
    raise AssertionError("run did not finish")


async def _two_runs(tmp_path: Path) -> list[str]:
    settings = Settings(data_dir=tmp_path)
    provider = _RecordingProvider()
    app = create_app(settings, provider)
    # Startup seeded the owner's copies from defaults/.
    assert (tmp_path / "SOUL.md").is_file()
    assert (tmp_path / "MEMORY.md").is_file()
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://maxd.test", trust_env=False
    ) as client:
        created = await client.post("/v1/conversations", json={}, headers=headers)
        assert created.status_code == 201
        conversation_id = str(created.json()["id"])
        for text in ("first", "second"):
            posted = await client.post(
                f"/v1/conversations/{conversation_id}/messages",
                json={"text": text},
                headers=headers,
            )
            assert posted.status_code == 201
            await _wait_for_run(settings, str(posted.json()["run_id"]))
            (tmp_path / "SOUL.md").write_text("Edited soul: answer in verse.\n", encoding="utf-8")
    return provider.system_prompts


def test_run_sees_soul_edited_between_runs(tmp_path: Path) -> None:
    prompts = asyncio.run(_two_runs(tmp_path))
    assert len(prompts) == 2
    assert "Edited soul" not in prompts[0]
    assert "\nEdited soul: answer in verse.\n</soul revision=" in prompts[1]
    assert "<memory revision=" in prompts[1]
