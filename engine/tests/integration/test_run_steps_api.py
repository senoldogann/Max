"""Task 539: activity rows carry the stored outcome; steps group by agent."""

import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.agent.prompt_claude import SUB_AGENT_TYPE
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import MCP_PATH, PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.registry import JsonObject as ToolArguments
from maxd.agent.tools.registry import ToolRegistry, ToolResult, ToolSpec
from maxd.api import create_app_with_mcp
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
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


async def _no_goals(run: RunContext, arguments: ToolArguments) -> ToolResult:
    del run, arguments
    return ToolResult("no goals", False)


class SubagentProvider:
    """Main starts a sub-agent, which lists goals through Max; then the reply lands.

    The sub-agent's call reaches Max's MCP server the way the CLI makes it: the run's
    bearer token and the call's id in ``_meta`` (task 547), so its step is the one the
    call records, stamped with the agent the stream named.
    """

    def __init__(self, mcp: LocalMcp) -> None:
        self.mcp = mcp
        self.call_errors: list[bool] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, choice
        assert mcp is not None and mcp.sub_agents
        yield ToolCall(id="task-1", name="subagent")
        yield ToolCall(id="goals-1", name="goal_list", agent=1, depth=1, agent_type=SUB_AGENT_TYPE)
        self.call_errors.append(await self._call(mcp.token, "goals-1", "goal_list"))
        yield TextDelta(text="Aramayı yaptım. Sonuç hazır.")
        yield Done()

    async def _call(self, token: str, call_id: str, name: str) -> bool:
        transport = httpx.ASGITransport(app=self.mcp)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            answer = await client.post(
                MCP_PATH,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": name,
                        "arguments": {},
                        "_meta": {PROVIDER_CALL_ID_META: call_id},
                    },
                },
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json, text/event-stream",
                },
            )
        assert answer.status_code == 200
        return bool(answer.json()["result"]["isError"])


def test_activity_outcome_and_grouped_steps(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    mcp = LocalMcp(
        BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        ),
        ToolRegistry(((ToolSpec("goal_list", "Goals.", {"type": "object"}), _no_goals),)),
        RunTokens(),
    )
    provider = SubagentProvider(mcp)
    app = create_app_with_mcp(settings, provider, mcp)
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
        assert [step["kind"] for step in sub_steps] == ["goal_read"]
        assert (sub_steps[0]["agent"], sub_steps[0]["depth"]) == (1, 1)
        assert sub_steps[0]["outcome"] == "ok"
        assert provider.call_errors == [False]

        assert client.get("/v1/runs/nope/steps").status_code == 404
        version = client.get("/v1/version").json()
        assert "activity_run_steps" in version["features"]
