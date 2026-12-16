"""Task 614: fixed-program native launch shape, command gate and cleanup."""

import asyncio
import os
from collections.abc import Coroutine
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.pty_probe import open_terminal_probe
from maxd.shell.pty_host import open_echo_host
from maxd.shell.pty_session import PtySessionUnavailable
from maxd.store import ConversationStore, RunStore
from maxd.store.conversation_taint import ConversationTaintStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS


def _run(coro: Coroutine[object, object, None]) -> None:
    async def bounded() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await coro

    asyncio.run(bounded())


def test_native_launch_uses_only_the_helper_sandbox_and_fixed_echo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        exited = asyncio.Event()
        launch = AsyncMock(spec=asyncio.create_subprocess_exec)

        class FakeChild:
            returncode: int | None = None

            def terminate(self) -> None:
                self.returncode = 143
                exited.set()

            async def wait(self) -> int:
                await exited.wait()
                return 143

        launch.return_value = FakeChild()
        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
        session = await open_echo_host(
            "/fixture/helper",
            tmp_path,
            tmp_path / "max",
            owner_run="run-a",
            live=lambda: True,
            approved=lambda: True,
        )
        call = launch.await_args
        assert call is not None
        assert call.args[:4] == ("/fixture/helper", "--pty", "--", "/usr/bin/sandbox-exec")
        assert call.args[4] == "-p" and "(deny network*)" in call.args[5]
        assert call.args[6:] == ("/bin/cat",)
        assert call.kwargs["start_new_session"] is True
        slave = call.kwargs["stdin"]
        assert call.kwargs["stdout"] == slave == call.kwargs["stderr"]
        with pytest.raises(OSError):
            os.fstat(slave)
        await session.close()
        assert exited.is_set()

    _run(scenario())


def test_cancelled_spawn_still_stops_the_just_created_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        starting, finish_spawn, stopped = asyncio.Event(), asyncio.Event(), asyncio.Event()
        launch = AsyncMock(spec=asyncio.create_subprocess_exec)

        class FakeChild:
            returncode: int | None = None

            def terminate(self) -> None:
                self.returncode = 143
                stopped.set()

            async def wait(self) -> int:
                await stopped.wait()
                return 143

        async def hold(*_args: object, **_kwargs: object) -> FakeChild:
            starting.set()
            await finish_spawn.wait()
            return FakeChild()

        launch.side_effect = hold
        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
        pending = asyncio.create_task(
            open_echo_host(
                "/fixture/helper",
                tmp_path,
                tmp_path / "max",
                owner_run="r",
                live=lambda: True,
                approved=lambda: True,
            )
        )
        try:
            await starting.wait()
            pending.cancel()
            await asyncio.sleep(0)
            pending.cancel()
        finally:
            finish_spawn.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert stopped.is_set()

    _run(scenario())


def test_probe_marks_taint_and_does_not_spawn_when_gate_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        database = tmp_path / "max.sqlite3"
        conversation = ConversationStore(database).create_conversation("terminal fixture")
        record = RunStore(database).create_run(conversation.id)
        run = RunContext(record.id, "full_auto", None, conversation.id, ConversationTaint(False))

        class Deny(FullAutoGate):
            async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
                assert run.taint.is_stored() and tool == "shell_run"
                assert target.command == "/bin/cat"
                return GateDecision(False, "denied fixture")

        launch = AsyncMock()
        monkeypatch.setattr("maxd.agent.tools.pty_probe.open_echo_host", launch)
        with pytest.raises(PtySessionUnavailable, match="denied fixture"):
            await open_terminal_probe(
                run,
                Deny(),
                ConversationTaintStore(database),
                "/fixture/helper",
                tmp_path,
                live=lambda: True,
            )
        launch.assert_not_awaited()

    _run(scenario())


def test_revoked_approval_does_not_spawn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        launch = AsyncMock(spec=asyncio.create_subprocess_exec)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
        with pytest.raises(PtySessionUnavailable):
            await open_echo_host(
                "/fixture/helper",
                tmp_path,
                tmp_path / "max",
                owner_run="r",
                live=lambda: True,
                approved=lambda: False,
            )
        launch.assert_not_awaited()

    _run(scenario())
