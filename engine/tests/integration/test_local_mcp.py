"""Exercise the local MCP endpoint and Max's tools through an actual MCP client."""

import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, PROVIDER_CALL_ID_META, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import create_app_with_mcp
from maxd.api.auth import API_VERSION
from maxd.browser.driver import BrowserConfig, parse_snapshot_refs
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import ChatMessage, Done, Provider, StreamEvent, TextDelta, ToolCall
from maxd.providers.claude_cli import ClaudeSubscriptionProvider, McpConnection
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.policy import PolicyStore
from maxd.store.start_policy import StartPolicy
from support.gates import FullAutoGate
from support.mcp_client import mcp_http_client
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS

_PAGE = """<!doctype html><h1>Max fixture heading</h1>
<button onclick="document.querySelector('h1').textContent='Max fixture clicked'">Change</button>"""
_STUBBORN = """<!doctype html><button>I'm not a robot</button>"""
_CLAUDE = shutil.which("claude")


class _RecordingGate:
    def __init__(self) -> None:
        self.targets: list[tuple[str, ToolTarget]] = []
        self.block_changes = True

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append((tool, target))
        if self.block_changes and tool == "browser_act":
            return GateDecision(False, "Fixture action stopped")
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _make_mcp(tmp_path: Path, gate: Gate) -> LocalMcp:
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )
    registry = BrowserTools(browser, gate).registry()
    files = BrowserFileTools.on_this_mac(browser, gate, tmp_path, tmp_path / "data").registry()
    return LocalMcp(browser, registry.combined(files), RunTokens())


def _app(settings: Settings, mcp: LocalMcp, provider: Provider) -> FastAPI:
    app = create_app_with_mcp(settings, provider, mcp)

    @app.get("/fixture")
    async def fixture() -> HTMLResponse:
        return HTMLResponse(_PAGE)

    @app.get("/stubborn")
    async def stubborn() -> HTMLResponse:
        return HTMLResponse(_STUBBORN)

    return app


@asynccontextmanager
async def _serve(listener: socket.socket, app: FastAPI) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("The Max test server did not start")
                await asyncio.sleep(0.01)
        yield
    finally:
        server.should_exit = True
        await task


def _text(result: types.CallToolResult) -> str:
    return "\n".join(item.text for item in result.content if isinstance(item, types.TextContent))


async def _browser_calls(client: ClientSession, url: str, gate: _RecordingGate) -> None:
    tools = await client.list_tools()
    # Task 343: browser tools are core, so each asks Claude Code to load its
    # definition upfront instead of deferring it behind ToolSearch.
    assert all(tool.meta == {"anthropic/alwaysLoad": True} for tool in tools.tools)
    assert {tool.name for tool in tools.tools} == {
        "browser_navigate",
        "browser_look",
        "browser_find",
        "browser_act",
        "browser_check",
        "browser_screenshot",
        "browser_upload",
    }
    navigated = await client.call_tool("browser_navigate", {"url": url})
    assert not navigated.is_error
    assert "Max fixture heading" in _text(navigated)
    looked = await client.call_tool("browser_look", {})
    assert not looked.is_error
    button = next(
        ref for ref, target in parse_snapshot_refs(_text(looked)).items() if target.name == "Change"
    )
    action = {"steps": [{"action": "click", "ref": button}]}
    denied = await client.call_tool("browser_act", action)
    assert denied.is_error and _text(denied) == "Fixture action stopped"
    # The fixture is served from loopback, so the act's target says so (task 246).
    assert gate.targets[-1] == (
        "browser_act",
        ToolTarget(url, "click", "button", "Change", local_network=True),
    )
    assert "Max fixture heading" in _text(await client.call_tool("browser_look", {}))
    gate.block_changes = False
    clicked = await client.call_tool("browser_act", action)
    assert not clicked.is_error
    assert "Max fixture clicked" in _text(clicked)
    await client.call_tool("browser_navigate", {"url": url.removesuffix("/fixture") + "/stubborn"})
    checked = await client.call_tool("browser_check", {"timeout_s": 3})
    assert not checked.is_error
    assert _text(checked).startswith("unfinished:")
    images = [item for item in checked.content if isinstance(item, types.ImageContent)]
    assert len(images) == 1
    assert images[0].mime_type == "image/jpeg"
    assert base64.b64decode(images[0].data)[:2] == b"\xff\xd8"
    shot = await client.call_tool("browser_screenshot", {})
    assert not shot.is_error
    [png] = [item for item in shot.content if isinstance(item, types.ImageContent)]
    assert png.mime_type == "image/png"
    assert base64.b64decode(png.data)[:8] == b"\x89PNG\r\n\x1a\n"


async def _integration(tmp_path: Path) -> None:
    gate = _RecordingGate()
    mcp = _make_mcp(tmp_path, gate)
    provider = ClaudeSubscriptionProvider(Path("never-started"), tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        site = f"http://127.0.0.1:{listener.getsockname()[1]}"
        endpoint = site + MCP_PATH
        token = mcp.tokens.mint(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
        async with _serve(listener, _app(settings, mcp, provider)):
            async with httpx.AsyncClient(timeout=HANG_GUARD_SECONDS, trust_env=False) as client:
                phone = DeviceTokenStore(Settings(data_dir=tmp_path).database_path)
                device_token = phone.create_device_token("fixture phone")
                rejected = await client.post(
                    endpoint, headers={"Authorization": f"Bearer {device_token}"}
                )
                assert rejected.status_code == 401
                assert (await client.post(endpoint)).status_code == 401
                wrong_host = await client.post(
                    endpoint,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Host": "not-max.invalid",
                    },
                )
                assert wrong_host.status_code == 421
            async with (
                mcp_http_client(token) as authorized,
                streamable_http_client(endpoint, http_client=authorized) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                await _browser_calls(session, site + "/fixture", gate)
            mcp.tokens.revoke(token)
            async with httpx.AsyncClient(timeout=HANG_GUARD_SECONDS, trust_env=False) as client:
                rejected = await client.post(endpoint, headers={"Authorization": f"Bearer {token}"})
                assert rejected.status_code == 401


def test_local_mcp_browser_tools_reject_device_tokens_and_gate_actions(tmp_path: Path) -> None:
    asyncio.run(_integration(tmp_path))


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_live_claude_reads_local_fixture_through_max_tools(tmp_path: Path) -> None:
    if os.environ.get("MAX_RUN_LIVE") != "1":
        pytest.skip("set MAX_RUN_LIVE=1 to run the real Claude model")
    assert _CLAUDE is not None
    asyncio.run(_live(tmp_path, Path(_CLAUDE)))


async def _live(tmp_path: Path, executable: Path) -> None:
    mcp = _make_mcp(tmp_path, FullAutoGate())
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        site = f"http://127.0.0.1:{listener.getsockname()[1]}"
        token = mcp.tokens.mint(
            RunContext("live-fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        connection = McpConnection(site + MCP_PATH, token)
        provider = ClaudeSubscriptionProvider(executable, tmp_path)
        settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
        async with _serve(listener, _app(settings, mcp, provider)), asyncio.timeout(90):
            prompt = f"Use browser_navigate to open {site}/fixture and reply with the page heading."
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", prompt)],
                    "Use only Max's MCP browser tools.",
                    connection,
                    CLI_DEFAULT,
                )
            ]
    assert isinstance(events[-1], Done)
    assert any(isinstance(event, ToolCall) and event.name == "browser_navigate" for event in events)
    assert "Max fixture heading" in "".join(
        event.text for event in events if isinstance(event, TextDelta)
    )


class _Overlap:
    def __init__(self) -> None:
        self.entered: set[str] = set()
        self.simultaneous = asyncio.Event()

    async def echo_context(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        self.entered.add(run.run_id)
        if len(self.entered) == 2:
            self.simultaneous.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await self.simultaneous.wait()
        return ToolResult(json.dumps([run.run_id, run.approval_mode, run.schedule_id]), False)


class _McpProvider:
    def __init__(self) -> None:
        self.results: asyncio.Queue[tuple[str, McpConnection, str]] = asyncio.Queue()
        self.finish = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        # As the CLI does: name the call on the stream, then send its id (review 529 r4, M1).
        call_id = f"call-{owner_text(messages[-1])}"
        yield ToolCall(call_id, "echo_context", "{}")
        async with (
            mcp_http_client(mcp.token) as authorized,
            streamable_http_client(mcp.url, http_client=authorized) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            result = await session.call_tool(
                "echo_context", {"run_id": "untrusted"}, meta={PROVIDER_CALL_ID_META: call_id}
            )
        assert not result.is_error
        await self.results.put((owner_text(messages[-1]), mcp, _text(result)))
        await self.finish.wait()
        yield Done()


async def _start_chat(client: httpx.AsyncClient, prompt: str) -> tuple[str, str]:
    created = await client.post("/v1/conversations", json={})
    created.raise_for_status()
    conversation_id = str(created.json()["id"])
    response = await client.post(
        f"/v1/conversations/{conversation_id}/messages", json={"text": prompt}
    )
    response.raise_for_status()
    return str(response.json()["run_id"]), conversation_id


async def _assert_terminal_revocation(
    client: httpx.AsyncClient,
    provider: _McpProvider,
    runs: dict[str, tuple[str, str]],
    mcp: LocalMcp,
    expected_policy: StartPolicy,
) -> None:
    credentials: list[McpConnection] = []
    for _ in runs:
        prompt, credential, observed = await provider.results.get()
        run_id, conversation_id = runs[prompt]
        assert json.loads(observed) == [run_id, "full_auto", None]
        assert mcp.tokens.resolve(credential.token) == RunContext(
            run_id,
            "full_auto",
            None,
            conversation_id,
            ConversationTaint(False),
            start_policy=expected_policy,
        )
        credentials.append(credential)
    assert len({credential.token for credential in credentials}) == 2

    provider.finish.set()
    for run_id, _conversation_id in runs.values():
        finished = await client.get(f"/v1/runs/{run_id}/events")
        assert "event: done" in finished.text
    for credential in credentials:
        refused = await client.post(
            credential.url,
            headers={"Authorization": f"Bearer {credential.token}"},
        )
        assert refused.status_code == 401


async def _concurrent_runs(tmp_path: Path) -> None:
    overlap = _Overlap()
    provider = _McpProvider()
    registry = ToolRegistry(
        (
            (
                ToolSpec(
                    "echo_context",
                    "Echo resolved fixture context.",
                    {
                        "type": "object",
                    },
                ),
                overlap.echo_context,
            ),
        )
    )
    mcp = LocalMcp(
        BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        ),
        registry,
        RunTokens(),
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
        app = _app(settings, mcp, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
        expected_policy = StartPolicy(
            mode="full_auto",
            conversation_mode="full_auto",
            schedule_mode=None,
            policy=PolicyStore(settings.database_path).read(),
        )
        async with (
            _serve(listener, app),
            asyncio.timeout(HANG_GUARD_SECONDS),
            httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{settings.port}",
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
                timeout=HANG_GUARD_SECONDS,
                trust_env=False,
            ) as client,
        ):
            prompts = ("first", "second")
            ids = await asyncio.gather(*(_start_chat(client, prompt) for prompt in prompts))
            await _assert_terminal_revocation(
                client, provider, dict(zip(prompts, ids, strict=True)), mcp, expected_policy
            )


def test_two_live_http_runs_keep_separate_context_and_revoke_at_completion(tmp_path: Path) -> None:
    """Task 386: each temporary HTTP lease also carries its admission policy."""
    asyncio.run(_concurrent_runs(tmp_path))


async def _long_transport_probe(tmp_path: Path, executable: Path) -> None:
    released = asyncio.Event()
    went_the_distance = asyncio.Event()

    async def hold(run: RunContext, args: JsonObject) -> ToolResult:
        # This is deliberately not the production broker. Production expires
        # at ten minutes; the probe tests that transport survives beyond it.
        try:
            async with asyncio.timeout(11 * 60):
                await released.wait()
        except TimeoutError:
            went_the_distance.set()
            return ToolResult("approval-transport-probe-finished", False)
        return ToolResult("The probe was stopped.", True)

    registry = ToolRegistry(
        (
            (
                ToolSpec(
                    "approval_transport_probe",
                    "Wait for the approval transport test.",
                    {"type": "object"},
                ),
                hold,
            ),
        )
    )
    mcp = LocalMcp(
        BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        ),
        registry,
        RunTokens(),
    )
    provider = ClaudeSubscriptionProvider(executable, tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        settings = Settings(data_dir=tmp_path, port=int(listener.getsockname()[1]))
        connection = McpConnection(
            f"http://127.0.0.1:{settings.port}{MCP_PATH}",
            mcp.tokens.mint(
                RunContext(
                    "long-probe", "ask_risky", None, "fixture-chat", ConversationTaint(False)
                )
            ),
        )
        async with _serve(listener, _app(settings, mcp, provider)):
            try:
                async with asyncio.timeout(760):
                    events = [
                        event
                        async for event in provider.stream(
                            [
                                ChatMessage(
                                    "user",
                                    "Call approval_transport_probe once and repeat its result.",
                                )
                            ],
                            "This is a test. Use the named fixture tool exactly once.",
                            connection,
                            CLI_DEFAULT,
                        )
                    ]
                assert went_the_distance.is_set(), "The CLI ended before the 11-minute tool reply."
                assert events and isinstance(events[-1], Done)
                text = "".join(event.text for event in events if isinstance(event, TextDelta))
                assert "approval-transport-probe-finished" in text
            finally:
                released.set()
                mcp.tokens.revoke(connection.token)


@pytest.mark.live
@pytest.mark.skipif(_CLAUDE is None, reason="the Claude Code CLI is not installed")
def test_live_claude_tolerates_eleven_minute_wait(tmp_path: Path) -> None:
    if os.environ.get("MAX_RUN_LONG_MCP") != "1":
        pytest.skip("set MAX_RUN_LONG_MCP=1 to run the real 11-minute transport probe")
    assert _CLAUDE is not None
    status = subprocess.run(
        [_CLAUDE, "auth", "status"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=HANG_GUARD_SECONDS,
        check=False,
    )
    if status.returncode != 0:
        pytest.skip("Claude Code is not signed in")
    asyncio.run(_long_transport_probe(tmp_path, Path(_CLAUDE)))
