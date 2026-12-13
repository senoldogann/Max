"""shell_run, shell_poll and shell_kill behind the real gate (task 321).

Tests that start a command need ``sandbox-exec`` and are marked ``mac``;
they use ``/usr/bin/env`` as a pass-through helper. The helper's own
disclaim is tested in ``test_shell_mac.py``.
"""

import asyncio
import os
import re
import sys
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.shell import TAINTED_CARD, UNAVAILABLE, ShellTools
from maxd.hands.sandbox import sandbox_paths
from maxd.hands.shell_class import SUDO_REFUSAL
from maxd.store.conversation_taint import ConversationTaintStore
from support.policy_fixture import PolicyFixture
from support.shell_fixture import PASS_THROUGH, answer_card, call, shell_tools

mac = pytest.mark.skipif(sys.platform != "darwin", reason="needs sandbox-exec")


def _setup(tmp_path: Path, helper: Path | None) -> tuple[PolicyFixture, ShellTools]:
    home = tmp_path / "home"
    home.mkdir()
    fixture = PolicyFixture(tmp_path / "data", 3)
    return fixture, shell_tools(fixture, helper, home)


def _tainted(fixture: PolicyFixture, run: RunContext) -> RunContext:
    ConversationTaintStore(fixture.settings.database_path).mark_run(run.run_id)
    run.taint.mark_stored()
    return run


def test_rm_asks_as_delete_and_a_denial_runs_nothing(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        run = fixture.run("ask_risky")
        task = asyncio.create_task(call(tools, run, "shell_run", {"command": "rm -rf build"}))
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "delete"
        assert pending.categories == ("delete", "run_commands")
        await answer_card(fixture, False)
        result = await task
        assert result.is_error
        assert "did not approve" in result.text

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("command", "category"),
    [("python3 -V", "run_commands"), ("curl https://example.com", "send")],
)
def test_ask_risky_asks_for_a_command_off_the_allowlist(
    tmp_path: Path, command: str, category: str
) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        task = asyncio.create_task(
            call(tools, fixture.run("ask_risky"), "shell_run", {"command": command})
        )
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == category
        await answer_card(fixture, False)
        assert (await task).is_error

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("command", "tainted"), [("osascript -e 'beep'", False), ("python3 -V", True)]
)
def test_osascript_and_tainted_commands_ask_in_full_auto(
    tmp_path: Path, command: str, tainted: bool
) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        run = fixture.run("full_auto")
        if tainted:
            _tainted(fixture, run)
        task = asyncio.create_task(call(tools, run, "shell_run", {"command": command}))
        await answer_card(fixture, False)
        assert (await task).is_error

    asyncio.run(scenario())


def test_a_block_refuses_without_a_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        fixture.set_policy("run_commands", "block")
        result = await call(tools, fixture.run("full_auto"), "shell_run", {"command": "make"})
        assert "Blocked by permissions: run_commands" in result.text
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_sudo_is_refused_before_the_gate(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        result = await call(tools, fixture.run("full_auto"), "shell_run", {"command": "sudo ls"})
        assert result == result.__class__(SUDO_REFUSAL, True)
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_without_the_helper_the_shell_is_unavailable(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, None)
        result = await call(tools, fixture.run("full_auto"), "shell_run", {"command": "echo hi"})
        assert result.text == UNAVAILABLE
        assert result.is_error

    asyncio.run(scenario())


def test_a_tainted_card_must_show_the_whole_command(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        run = _tainted(fixture, fixture.run("full_auto"))
        for command in ("python3 -c '" + "x" * 300 + "'", "python3  -V", "python3 -V​"):
            result = await call(tools, run, "shell_run", {"command": command})
            assert result.text == TAINTED_CARD
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_a_sync_run_is_capped_at_100_seconds(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        arguments: JsonObject = {"command": "sleep 1", "timeout_s": 101}
        result = await call(tools, fixture.run("full_auto"), "shell_run", arguments)
        assert result.is_error
        assert "background true" in result.text

    asyncio.run(scenario())


class _EndsAfterApproval:
    """Allows the call, then reports the run ended at the pre-spawn re-check."""

    def __init__(self) -> None:
        self.checks = 0

    def live(self) -> bool:
        self.checks += 1
        return self.checks < 2

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True, live=self.live)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


@mac
@pytest.mark.mac
def test_live_is_rechecked_right_before_the_spawn(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, _ = _setup(tmp_path, PASS_THROUGH)
        gate = _EndsAfterApproval()
        data = fixture.settings.data_dir
        tools = ShellTools(
            gate,
            PASS_THROUGH,
            lambda: sandbox_paths(Path.home(), data, Path("/Applications/Max.app"), None),
            ConversationTaintStore(fixture.settings.database_path),
            tmp_path / "home",
        )
        marker = tmp_path / "home" / "ran"
        result = await call(
            tools, fixture.run("full_auto"), "shell_run", {"command": f"touch {marker}"}
        )
        assert "This run has ended" in result.text
        assert gate.checks == 2
        assert not marker.exists()

    asyncio.run(scenario())


@mac
@pytest.mark.mac
def test_echo_runs_without_asking_and_secrets_stay_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_LOCAL_MCP_TOKEN", "local-token-123456")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret_abcdef")

    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        run = fixture.run("ask_risky")
        result = await call(tools, run, "shell_run", {"command": "echo hello"})
        assert not result.is_error, result.text
        assert result.text.startswith("[exit 0 in ")
        assert "hello" in result.text
        assert fixture.store.list(["pending"], 10) == []
        free = fixture.run("full_auto")
        listed = await call(tools, free, "shell_run", {"command": "env; cat ~/x 2>&1"})
        assert "TERM=dumb" in listed.text
        for leaked in ("MAX_LOCAL_MCP_TOKEN", "local-token", "GITHUB_TOKEN", "ghp_secret"):
            assert leaked not in listed.text

    asyncio.run(scenario())


@mac
@pytest.mark.mac
def test_a_timeout_kills_the_whole_process_group(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        arguments: JsonObject = {"command": "sleep 60 & echo child=$!; wait", "timeout_s": 1}
        result = await call(tools, fixture.run("full_auto"), "shell_run", arguments)
        assert result.is_error
        assert "timed out after 1s" in result.text
        found = re.search(r"child=(\d+)", result.text)
        assert found is not None
        await asyncio.sleep(0.2)
        with pytest.raises(ProcessLookupError):
            os.kill(int(found.group(1)), 0)

    asyncio.run(scenario())


@mac
@pytest.mark.mac
def test_a_network_command_taints_the_conversation(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        run = fixture.run("full_auto")
        quiet = await call(tools, run, "shell_run", {"command": "echo quiet"})
        assert not quiet.is_error
        assert not run.taint.is_set()
        result = await call(tools, run, "shell_run", {"command": "curl --version"})
        assert not result.is_error, result.text
        assert run.taint.is_set()
        # The latch knows the flag reached the store.
        assert run.taint.is_stored()

    asyncio.run(scenario())


async def _network_job(fixture: PolicyFixture, tools: ShellTools, command: str) -> str:
    arguments: JsonObject = {"command": command, "background": True, "timeout_s": 120}
    started = await call(tools, fixture.run("full_auto"), "shell_run", arguments)
    found = re.search(r"job ([0-9a-f]{16})", started.text)
    assert found is not None, started.text
    return found.group(1)


@mac
@pytest.mark.mac
def test_polling_a_network_job_taints_the_conversation(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        job_id = await _network_job(fixture, tools, "curl --version")
        later = fixture.run("full_auto")
        polled = await call(tools, later, "shell_poll", {"job_id": job_id})
        for _ in range(100):
            polled = await call(tools, later, "shell_poll", {"job_id": job_id})
            if "[exit 0 in " in polled.text:
                break
            await asyncio.sleep(0.05)
        assert "curl" in polled.text
        assert later.taint.is_set()

    asyncio.run(scenario())


@mac
@pytest.mark.mac
def test_killing_a_network_job_taints_the_conversation(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture, tools = _setup(tmp_path, PASS_THROUGH)
        job_id = await _network_job(fixture, tools, "curl --version && sleep 60")
        later = fixture.run("full_auto")
        running = await call(tools, later, "shell_poll", {"job_id": job_id})
        assert "still running" in running.text
        killed = await call(tools, later, "shell_kill", {"job_id": job_id})
        assert killed.text.startswith("[killed after ")
        assert later.taint.is_set()
        missing = await call(tools, later, "shell_poll", {"job_id": "0" * 16})
        assert missing.is_error
        await tools.close()

    asyncio.run(scenario())
