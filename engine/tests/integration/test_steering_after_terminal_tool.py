"""A queued owner message survives a run that a terminal tool ended (task 742).

Found by dot's audit of main d7a237a5 (task 742). ``ask_owner`` ends the
turn, and the stream drops everything after that tool's result; the same
call's MCP boundary still claimed the queued message as steering and marked
its run done, so the owner's words reached no reply and never ran.
"""

import asyncio
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.settings import Settings
from maxd.store import RunStore
from support.steering_server import SteeringProvider, steering_client
from support.waits import HANG_GUARD_SECONDS


async def _ends_turn(run: RunContext, arguments: JsonObject) -> ToolResult:
    """A terminal tool, as ``ask_owner`` is: its result ends the reply."""
    run.activity.end_turn()
    return ToolResult("question presented; end the reply", False)


def test_a_message_queued_behind_a_terminal_tool_runs_exactly_once(tmp_path: Path) -> None:
    asyncio.run(_terminal_tool(tmp_path))


async def _terminal_tool(tmp_path: Path) -> None:
    provider = SteeringProvider()
    async with steering_client(tmp_path, provider, _ends_turn) as client:
        created = await client.post("/v1/conversations", json={})
        path = f"/v1/conversations/{created.json()['id']}/messages"
        first = await client.post(path, json={"text": "use the first plan"})
        await asyncio.wait_for(provider.started.wait(), HANG_GUARD_SECONDS)
        queued = await client.post(path, json={"text": "stop, use X instead"})
        assert queued.json()["run_state"] == "queued"
        provider.call_tool.set()
        first_events = await client.get(f"/v1/runs/{first.json()['run_id']}/events")
        assert "event: done" in first_events.text
        queued_id = str(queued.json()["run_id"])
        queued_events = await client.get(f"/v1/runs/{queued_id}/events")
        assert "event: done" in queued_events.text

        # The ended run's tool results carry no owner note.
        assert provider.tool_texts == [["question presented; end the reply"]] * 2
        # The queued message ran on its own, exactly once, after the first.
        assert len(provider.histories) == 2
        assert provider.histories[0] == ["use the first plan"]
        assert provider.histories[1][-1] == "stop, use X instead"
        run = RunStore(Settings(data_dir=tmp_path).database_path).get_run(queued_id)
        assert run is not None
        assert run.status == "done" and run.steered_into is None
