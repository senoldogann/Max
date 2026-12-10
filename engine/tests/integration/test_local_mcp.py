"""Exercise the local MCP endpoint and Max's tools through an actual MCP client."""

import asyncio
import os
import shutil
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.gate import FullAutoGate, Gate, GateDecision, ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.api import create_app_with_mcp
from maxd.browser.driver import BrowserConfig, parse_snapshot_refs
from maxd.browser.service import BrowserService
from maxd.providers.base import ChatMessage, Done, TextDelta, ToolCall
from maxd.providers.claude_cli import ClaudeSubscriptionProvider, McpConnection
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

_PAGE = """<!doctype html><h1>Max fixture heading</h1>
<button onclick="document.querySelector('h1').textContent='Max fixture clicked'">Change</button>"""
_CLAUDE = shutil.which("claude")


class _RecordingGate:
    def __init__(self) -> None:
        self.targets: list[tuple[str, ToolTarget]] = []
        self.block_changes = True

    async def check(self, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append((tool, target))
        if self.block_changes and tool == "browser_act":
            return GateDecision(False, "Fixture action stopped")
        return GateDecision(True)


def _make_mcp(tmp_path: Path, gate: Gate) -> LocalMcp:
    browser = BrowserService(BrowserConfig(tmp_path / "profile", channel=None, headless=True))
    return LocalMcp(browser, BrowserTools(browser, gate).registry())


def _app(tmp_path: Path, mcp: LocalMcp, provider: ClaudeSubscriptionProvider) -> FastAPI:
    app = create_app_with_mcp(Settings(data_dir=tmp_path), provider, mcp)

    @app.get("/fixture")
    async def fixture() -> HTMLResponse:
        return HTMLResponse(_PAGE)

    return app


@asynccontextmanager
async def _serve(listener: socket.socket, app: FastAPI) -> AsyncGenerator[None]:
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(5):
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
    assert {tool.name for tool in tools.tools} == {
        "browser_navigate",
        "browser_look",
        "browser_act",
    }
    navigated = await client.call_tool("browser_navigate", {"url": url})
    assert not navigated.isError
    assert "Max fixture heading" in _text(navigated)
    looked = await client.call_tool("browser_look", {})
    assert not looked.isError
    button = next(
        ref for ref, target in parse_snapshot_refs(_text(looked)).items() if target.name == "Change"
    )
    action = {"steps": [{"action": "click", "ref": button}]}
    denied = await client.call_tool("browser_act", action)
    assert denied.isError and _text(denied) == "Fixture action stopped"
    assert gate.targets[-1] == ("browser_act", ToolTarget(url, "click", "button", "Change"))
    assert "Max fixture heading" in _text(await client.call_tool("browser_look", {}))
    gate.block_changes = False
    clicked = await client.call_tool("browser_act", action)
    assert not clicked.isError
    assert "Max fixture clicked" in _text(clicked)


async def _integration(tmp_path: Path) -> None:
    gate = _RecordingGate()
    mcp = _make_mcp(tmp_path, gate)
    provider = ClaudeSubscriptionProvider(Path("never-started"), tmp_path, None)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        site = f"http://127.0.0.1:{listener.getsockname()[1]}"
        endpoint = site + MCP_PATH
        async with _serve(listener, _app(tmp_path, mcp, provider)):
            async with httpx.AsyncClient(trust_env=False) as client:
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
                    headers={"Authorization": f"Bearer {mcp.token}", "Host": "not-max.invalid"},
                )
                assert wrong_host.status_code == 421
            async with (
                httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {mcp.token}"}, trust_env=False
                ) as authorized,
                streamable_http_client(endpoint, http_client=authorized) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                await _browser_calls(session, site + "/fixture", gate)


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
        connection = McpConnection(site + MCP_PATH, mcp.token)
        provider = ClaudeSubscriptionProvider(executable, tmp_path, connection)
        async with _serve(listener, _app(tmp_path, mcp, provider)), asyncio.timeout(90):
            prompt = f"Use browser_navigate to open {site}/fixture and reply with the page heading."
            events = [
                event
                async for event in provider.stream(
                    [ChatMessage("user", prompt)], "Use only Max's MCP browser tools."
                )
            ]
    assert isinstance(events[-1], Done)
    assert any(isinstance(event, ToolCall) and event.name == "browser_navigate" for event in events)
    assert "Max fixture heading" in "".join(
        event.text for event in events if isinstance(event, TextDelta)
    )
