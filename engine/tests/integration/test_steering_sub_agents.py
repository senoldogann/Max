"""Owner steering reaches only the main agent (task 547, found in review 529 r3, N2).

A message the owner sends mid-run joins the run at a tool boundary (task 340). Since
the CLI may start sub-agents, a boundary can be a sub-agent's call; its result must not
claim the owner's words, which stay queued for the main agent's next call. The calls go
through Max's real MCP server the way the CLI makes them: the run's bearer token, and
the call's ``tool_use`` id in ``_meta`` under ``claudecode/toolUseId``.
"""

import asyncio
from pathlib import Path

import httpx

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.dispatch import FOREIGN_AGENT_REFUSAL, UNTRACED_AGENT_REFUSAL
from maxd.agent.tools.mcp_server import MCP_PATH, PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api.run_stream import RunToolAccess
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.store import ConversationStore, RunStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from support.waits import HANG_GUARD_SECONDS

_PROVIDER = "claude-subscription"
_NOTE = "<owner_message>\nstop, use X instead\n</owner_message>"


async def _echo(run: RunContext, arguments: JsonObject) -> ToolResult:
    del run, arguments
    return ToolResult("tool result", False)


def _busy_run(path: Path) -> tuple[RunContext, str]:
    """A running chat run and the owner's steering message queued behind it."""
    chat = ConversationStore(path).create_conversation("chat")
    first = accept_chat_message(path, chat.id, "use the first plan", _PROVIDER, None, ())
    steered = accept_chat_message(path, chat.id, "stop, use X instead", _PROVIDER, None, ())
    assert first is not None and steered is not None
    running = claim_next_chat_message(path, chat.id)
    assert running is not None and running.id == first
    return RunContext(first, "full_auto", None, chat.id, ConversationTaint(False)), steered


def _queued(path: Path, run_id: str) -> bool:
    run = RunStore(path).get_run(run_id)
    assert run is not None
    return run.status == "queued" and run.steered_into is None


async def _call(mcp: LocalMcp, token: str, call_id: str | None) -> tuple[list[str], bool]:
    """One ``echo`` call made as the CLI makes it; its text blocks and error flag.
    ``None`` sends no ``_meta``, as a CLI that stopped sending the id would."""
    params: dict[str, object] = {"name": "echo", "arguments": {}}
    if call_id is not None:
        params["_meta"] = {PROVIDER_CALL_ID_META: call_id}
    transport = httpx.ASGITransport(app=mcp)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        answer = await client.post(
            MCP_PATH,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": params,
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
            },
        )
    assert answer.status_code == 200
    result = answer.json()["result"]
    return [block["text"] for block in result["content"]], bool(result["isError"])


def _server(tmp_path: Path, tokens: RunTokens) -> LocalMcp:
    registry = ToolRegistry(((ToolSpec("echo", "Echo.", {"type": "object"}), _echo),))
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
    )
    return LocalMcp(browser, registry, tokens, steering_database=tmp_path / "max.db")


async def _sub_agent_then_main(tmp_path: Path) -> None:
    path = tmp_path / "max.db"
    run, steered = _busy_run(path)
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    run.activity.note_call_agent("main-call", 0, 0)
    tokens = RunTokens()
    token = tokens.mint(run)
    mcp = _server(tmp_path, tokens)
    async with mcp.sessions.run(), asyncio.timeout(HANG_GUARD_SECONDS):
        assert await _call(mcp, token, "worker-call") == (["tool result"], False)
        assert _queued(path, steered)

        texts, is_error = await _call(mcp, token, "main-call")
    assert not is_error and texts[0] == "tool result" and len(texts) == 2
    assert _NOTE in texts[1]
    assert not _queued(path, steered)


def test_a_sub_agent_call_leaves_owner_steering_for_the_main_agent(tmp_path: Path) -> None:
    """Found in review 529 r3 (N2): every MCP call claimed the queued owner messages,
    so a worker's call took them and the main agent never saw the owner's steering."""
    asyncio.run(_sub_agent_then_main(tmp_path))


async def _refused_calls(tmp_path: Path) -> None:
    path = tmp_path / "max.db"
    run, steered = _busy_run(path)
    run.activity.note_call_agent("foreign-call", 1, 1, "researcher")
    tokens = RunTokens()
    token = tokens.mint(run)
    mcp = _server(tmp_path, tokens)
    async with mcp.sessions.run(), asyncio.timeout(HANG_GUARD_SECONDS):
        assert await _call(mcp, token, "foreign-call") == ([FOREIGN_AGENT_REFUSAL], True)
        assert _queued(path, steered)
        # Ended first, so the unnamed call is refused at once, not after the 30 s cap
        # (found in review 529 r4, L4).
        run.activity.close_stream()
        assert await _call(mcp, token, "never-named") == ([UNTRACED_AGENT_REFUSAL], True)
        assert _queued(path, steered)


def test_a_refused_sub_agent_or_untraced_call_does_not_claim_owner_steering(
    tmp_path: Path,
) -> None:
    """Found in review 529 r3 (N2): a call dispatch had just refused, a foreign
    sub-agent's or one the stream never named, still claimed the owner's messages."""
    asyncio.run(_refused_calls(tmp_path))


async def _id_less_call(tmp_path: Path, sub_agents: bool) -> tuple[list[str], bool]:
    """One call with no ``_meta`` under the run's real tool lease, which sets the run's
    sub-agent flag before minting its token; the result, with the steering checked."""
    path = tmp_path / "max.db"
    run, steered = _busy_run(path)
    tokens = RunTokens()
    access = RunToolAccess("http://127.0.0.1:8770/mcp", tokens, sub_agents=sub_agents)
    mcp = _server(tmp_path, tokens)
    with access.lease(run) as connection:
        async with mcp.sessions.run(), asyncio.timeout(HANG_GUARD_SECONDS):
            answer = await _call(mcp, connection.token, None)
    assert _queued(path, steered) is sub_agents
    return answer


def test_an_id_less_call_in_a_sub_agent_run_is_refused_and_leaves_steering(
    tmp_path: Path,
) -> None:
    """Found in review 529 r4 (M1): an MCP call with no ``claudecode/toolUseId`` counted
    as the main agent's, so if the CLI stopped sending the id a worker's call would run
    with the main agent's power and claim the owner's steering. In a run whose lease
    may start sub-agents it is refused and the owner's message stays queued (the
    lease's flag itself found unchecked in the review of the r5 fix)."""
    answer = asyncio.run(_id_less_call(tmp_path, sub_agents=True))
    assert answer == ([UNTRACED_AGENT_REFUSAL], True)


def test_an_id_less_call_in_a_run_without_sub_agents_runs_and_steers(tmp_path: Path) -> None:
    """A run that starts no sub-agents has only the main agent, so its id-less call runs."""
    texts, is_error = asyncio.run(_id_less_call(tmp_path, sub_agents=False))
    assert not is_error and texts[0] == "tool result" and _NOTE in texts[1]
