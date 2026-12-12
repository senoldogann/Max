"""The gate's and a tool step's own lines, read back from a real sink (task 366).

The line is written by the call site, not by a test: the review's mutations
(dropping the gate's write, dropping the step's write, writing a model-chosen
tool name unchecked) all leave these tests red.
"""

# These tests read the two call-site helpers directly.
# pyright: reportPrivateUsage=false

import asyncio
import json
from pathlib import Path
from time import perf_counter

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.mcp_server import _sink_step
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from support.policy_fixture import PolicyFixture

_TARGET = ToolTarget("https://example.test/", "open")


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
            await asyncio.sleep(0.05)
            [pending] = fixture.store.list(["pending"], 10)
            assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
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


def test_a_tool_name_outside_the_registry_is_written_as_external(tmp_path: Path) -> None:
    set_sink(DiagnosticsSink(tmp_path, utc_now))
    try:
        registry = _registry()
        _sink_step("run-1", registry, "browser_open", ToolResult("done", False), perf_counter())
        _sink_step(
            "run-1", registry, "browser_open_the_page", ToolResult("no", True), perf_counter()
        )
    finally:
        set_sink(None)
    first, second = _lines(tmp_path, "tool_step")
    assert first["tool"] == "browser_open"
    assert first["outcome"] == "ok"
    # A model-chosen name is never written: the closed token stands in for it.
    assert second["tool"] == "external"
    assert second["outcome"] == "error"
