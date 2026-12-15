"""The gate's and a tool step's own lines, read back from a real sink (task 366).

The line is written by the call site, not by a test: the review's mutations
(dropping the gate's write, dropping the step's write, writing a model-chosen
tool name unchecked) all leave these tests red.
"""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.protected import SYSTEM_REFUSED_BUNDLE_IDS
from maxd.desktop.service import MAX_BUNDLE_IDS
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_TARGET = ToolTarget("https://example.test/", "open")


async def _pending_card(fixture: PolicyFixture) -> str:
    """The id of the card the gate opened, once the store holds it."""
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    return card.id


def _lines(log_dir: Path, kind: str) -> list[dict[str, object]]:
    path = log_dir / SINK_FILE_NAME
    if not path.exists():
        return []
    read = [json.loads(line) for line in path.read_text().splitlines()]
    return [line for line in read if line["kind"] == kind]


async def _handler(_run: RunContext, _arguments: JsonObject) -> ToolResult:
    return ToolResult("done", False)


def _registry() -> ToolRegistry:
    return ToolRegistry([(ToolSpec("browser_open", "open a page", {}), _handler)])


def test_an_allowed_check_writes_one_allowed_line(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")

        decision = asyncio.run(fixture.gate.check(run, "browser_open", _TARGET))

        assert decision.allowed
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["run_id"] == run.run_id
    assert line["tool"] == "browser_open"
    assert line["decision"] == "allowed"
    assert line["category"] == "web_browsing"
    assert line["resolution"] is None
    assert line["reason"] is None


def test_a_card_the_owner_denies_writes_the_resolution_and_owner_reason(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        async def scenario() -> bool:
            task = asyncio.create_task(fixture.gate.check(run, "browser_open", _TARGET))
            card = await _pending_card(fixture)
            assert fixture.broker.decide(card, False, fixture.device_id, None) is not None
            return (await task).allowed

        assert not asyncio.run(scenario())
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["decision"] == "asked"
    assert line["resolution"] == "denied"
    assert line["reason"] == "owner"


def test_a_block_refusal_writes_block_and_no_resolution(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "block")
        run = fixture.run("full_auto")

        assert not asyncio.run(fixture.gate.check(run, "browser_open", _TARGET)).allowed
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["decision"] == "refused"
    assert line["resolution"] is None
    assert line["reason"] == "block"


def test_a_card_that_expires_writes_expired_twice(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        # A broker that waits a twentieth of a second: the card expires unanswered.
        fixture = PolicyFixture(tmp_path, 0.05)
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        assert not asyncio.run(fixture.gate.check(run, "browser_open", _TARGET)).allowed
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["decision"] == "asked"
    assert line["resolution"] == "expired"
    assert line["reason"] == "expired"


@pytest.mark.parametrize(
    "bundle_id", [MAX_BUNDLE_IDS[0], sorted(SYSTEM_REFUSED_BUNDLE_IDS)[0]], ids=["max", "refused"]
)
def test_a_hard_deny_writes_its_reason(tmp_path: Path, bundle_id: str) -> None:
    """Max itself and a refused app (review of task 323, finding 3)."""
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        run = fixture.run("full_auto")
        target = ToolTarget("", "click", app_bundle_id=bundle_id)

        decision = asyncio.run(fixture.gate.check(run, "desktop_act", target))
        assert not decision.allowed
        assert "cannot be opened" not in decision.reason
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["decision"] == "refused"
    assert line["resolution"] is None
    assert line["reason"] == "hard_deny"


def test_a_check_cancelled_while_its_card_is_open_writes_its_line(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        fixture = PolicyFixture(tmp_path, 3)
        fixture.set_policy("web_browsing", "ask")
        run = fixture.run("full_auto")

        async def scenario() -> bool:
            task = asyncio.create_task(fixture.gate.check(run, "browser_open", _TARGET))
            await _pending_card(fixture)
            # The check task itself is cancelled while its card is open;
            # cancellation through broker.end_run has its own test.
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                return True
            return False

        assert asyncio.run(scenario())
    finally:
        set_sink(None)
    [line] = _lines(log_dir, "gate_decision")
    assert line["decision"] == "asked"
    assert line["resolution"] == "expired"
    assert line["reason"] == "ended"


def test_a_local_mcp_call_outside_the_registry_is_written_as_external(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    set_sink(DiagnosticsSink(log_dir, utc_now))
    try:
        browser = BrowserService(
            BrowserConfig(tmp_path / "profile", tmp_path / "runs"), None, HANDOFF_KEEP_SECONDS
        )
        mcp = LocalMcp(browser, _registry(), RunTokens())
        token = mcp.tokens.mint(
            RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }

        async def call(name: str) -> None:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=mcp), base_url="http://127.0.0.1"
            ) as client:
                answer = await client.post(
                    MCP_PATH,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": {}},
                    },
                    headers=headers,
                )
                assert answer.status_code == 200

        async def scenario() -> None:
            async with mcp.sessions.run():
                await call("browser_open")
                await call("browser_open_the_page")

        asyncio.run(scenario())
    finally:
        set_sink(None)
    first, second = _lines(log_dir, "tool_step")
    assert (first["run_id"], first["tool"], first["outcome"]) == ("run-1", "browser_open", "ok")
    # A model-chosen name is never written: the closed token stands in for it.
    assert (second["tool"], second["outcome"]) == ("external", "error")
