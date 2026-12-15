"""Task 539: activity rows carry the stored outcome; steps group by agent."""

import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore
from support.waits import HANG_GUARD_SECONDS


class SubagentProvider:
    """Main starts a sub-agent, which searches; then the reply lands."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, mcp, choice
        yield ToolCall(id="task-1", name="Task")
        yield ToolCall(id="search-1", name="web_search", agent=1, depth=1)
        yield TextDelta(text="Aramayı yaptım. Sonuç hazır.")
        yield Done()


def test_activity_outcome_and_grouped_steps(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, SubagentProvider())
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        conversation_id = str(client.post("/v1/conversations", json={}).json()["id"])
        posted = client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"text": "YouTube'da arama yap"},
        )
        run_id = str(posted.json()["run_id"])
        store = RunStore(settings.database_path)
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while time.monotonic() < deadline:
            run = store.get_run(run_id)
            if run is not None and run.status == "done":
                break
            time.sleep(0.02)
        else:
            raise AssertionError("run did not finish")

        items = cast(list[JsonObject], client.get("/v1/activity", params={"limit": 10}).json())
        item = next(row for row in items if row["id"] == run_id)
        assert item["title"] == "YouTube'da arama yap"
        assert item["outcome"] == "Aramayı yaptım."
        assert item["narrative"] == "Aramayı yaptım. Sonuç hazır."

        response = client.get(f"/v1/runs/{run_id}/steps")
        assert response.status_code == 200
        groups = cast(list[JsonObject], response.json()["groups"])
        assert [group["agent"] for group in groups] == [0, 1]
        main_steps = cast(list[JsonObject], groups[0]["steps"])
        sub_steps = cast(list[JsonObject], groups[1]["steps"])
        assert [step["kind"] for step in main_steps] == ["subagent_start"]
        assert [step["kind"] for step in sub_steps] == ["web_search"]
        assert sub_steps[0]["target"] is None

        assert client.get("/v1/runs/nope/steps").status_code == 404
        version = client.get("/v1/version").json()
        assert "activity_run_steps" in version["features"]
