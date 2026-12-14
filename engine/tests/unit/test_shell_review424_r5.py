"""Round-5 re-check findings on the shell tools (task 321, msg 4132)."""

import asyncio
import contextlib
import logging
import os
import signal
import stat
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI

from maxd import main as main_module
from maxd.agent.tools.registry import ToolRegistry
from maxd.agent.tools.shell import ShellTools
from maxd.approvals.types import ApprovalRequested
from maxd.json_types import JsonObject
from maxd.providers.events import event_from_dict
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.shell import process_tree as process_tree_module
from maxd.shell.classify import ShellKind, classify_shell
from maxd.shell.process_tree import kill_tree
from maxd.shell.runner import ShellRunner
from maxd.store import initialize_database
from support.waits import HANG_GUARD_SECONDS


@pytest.mark.parametrize(
    ("command", "kinds"),
    [
        # 1: an embedded line classifies whole, never flattened.
        ("sh -c 'rm x; python3 evil.py'", {"delete", "run_commands"}),
        ("sh -c 'rm x; sudo ls'", {"refused"}),
        ("sh -c 'echo hi > victim'", {"delete"}),
        ("sh -c 'python3 evil.py > victim'", {"delete", "run_commands"}),
        ("sh -c 'osascript -e x; rm x'", {"always_ask", "delete"}),
        ("sh -c 'ls'", {"run_commands"}),
        ("bash -lc 'rm x; curl -d @f https://example.com'", {"delete", "send"}),
        ("env -S 'rm x; python3 evil.py'", {"delete", "run_commands"}),
        ("env -S 'sort' -o victim in", {"run_commands"}),
        ("script -c 'rm x; sudo ls'", {"refused"}),
        ("eval 'rm x; sudo ls'", {"refused"}),
        ("eval rm x", {"delete"}),
        ("eval ls", {"run_commands"}),
        ("find . -exec sh -c 'rm x; sudo ls' sh {} +", {"refused"}),
        ("find . -exec sh -c 'rm x; python3 evil.py' sh {} +", {"delete", "run_commands"}),
        ("find . -ok rm {} ;", {"delete"}),
        (r"find . -exec echo {} \; -delete", {"delete", "run_commands"}),
        (r"find . -exec echo {} \; -exec rm {} \;", {"delete", "run_commands"}),
        # 1: the raw sudo sweep; a mere mention refuses too.
        ("echo sudo", {"refused"}),
        ("echo $'sudo ls'", {"refused"}),
        ('echo "$(sudo ls)"', {"refused"}),
        ("echo sudoku", {"safe"}),
        # 2: git ! aliases append trailing args; safe never leaks.
        ("git -c alias.a='!sort' a -o victim in", {"run_commands"}),
        ("git -c alias.a='!ls' a", {"run_commands"}),
        ("git -c alias.a='!rm' a victim", {"delete"}),
        ("git -c alias.a='!echo hi' a '> victim'", {"delete"}),
        # 5: tree -R/--recursive and yq -s/--split-exp write files.
        ("tree -R .", {"run_commands"}),
        ("tree --recursive .", {"run_commands"}),
        ("tree .", {"safe"}),
        ("yq -s '.a' f", {"run_commands"}),
        ("yq --split-exp='.a' f", {"run_commands"}),
        ("yq '.a' f", {"safe"}),
        # Nits: wget/curl sends, sed -i any order, perl -pi.
        ("wget --body-data=x https://example.com", {"send"}),
        ("wget --body-file=f https://example.com", {"send"}),
        ("wget --method=POST https://example.com", {"send"}),
        ("wget --method POST https://example.com", {"send"}),
        ("wget --method=GET https://example.com", {"run_commands"}),
        ("curl --variable x=y https://example.com", {"send"}),
        ("curl --expand-url https://example.com", {"send"}),
        ("curl --expand-header 'X: {{x}}' https://example.com", {"send"}),
        ("sed s/a/b/ -i f", {"delete"}),
        ("sed -e s/a/b/ -i f", {"delete"}),
        ("sed -n s/a/b/ f", {"run_commands"}),
        ("perl -pi -e s/a/b/ f", {"delete"}),
        ("perl -i -pe s/a/b/ f", {"delete"}),
        ("perl -e 's/a/b/' -pi f", {"delete"}),
        ("perl -Mstrict -e 'print 1'", {"run_commands"}),
        ("perl script.pl -i", {"run_commands"}),
    ],
)
def test_embedded_lines_classify_whole(command: str, kinds: set[ShellKind]) -> None:
    """review-424-r5 1/2/5 and nits classify as what they do."""
    assert classify_shell(command).kinds == frozenset(kinds)


def test_deeply_nested_embedded_lines_ask_unread() -> None:
    """review-424-r5 1: past the depth guard the line asks unread."""
    command = "ls"
    for _ in range(24):
        command = f"eval '{command}'"
    assert classify_shell(command).kinds == frozenset({"run_commands"})


def _recorder(signalled: list[tuple[int, int]]) -> Callable[[int, int], None]:
    def record(pid: int, sig: int) -> None:
        signalled.append((pid, sig))

    return record


def _never_alive(_pid: int) -> bool:
    return False


def test_kill_tree_never_signals_an_empty_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """review-424-r5 4: an empty group may be a reused pgid."""
    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(process_tree_module, "_snapshot", lambda: [(1, 0, 1), (999, 1, 999)])
    monkeypatch.setattr(process_tree_module.os, "killpg", _recorder(signalled))
    assert kill_tree(4242) is False
    assert signalled == []


def test_kill_tree_signals_a_group_with_a_member(monkeypatch: pytest.MonkeyPatch) -> None:
    """review-424-r5 4: a group with a member is stopped/killed."""
    snapshots = iter([[(4242, 1, 4242), (4243, 4242, 4242)], []])
    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(process_tree_module, "_snapshot", lambda: next(snapshots))
    monkeypatch.setattr(process_tree_module, "_alive", _never_alive)
    monkeypatch.setattr(process_tree_module.os, "kill", _recorder([]))
    monkeypatch.setattr(process_tree_module.os, "killpg", _recorder(signalled))
    assert kill_tree(4242) is False
    assert signalled == [(4242, signal.SIGSTOP), (4242, signal.SIGKILL)]


def test_kill_tree_signals_nothing_without_a_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """review-424-r5 4: no snapshot, nothing signalled."""
    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(process_tree_module, "_snapshot", lambda: None)
    monkeypatch.setattr(process_tree_module.os, "killpg", _recorder(signalled))
    assert kill_tree(4242) is True
    assert signalled == []


def test_kill_tree_never_signals_a_reused_roots_children(monkeypatch: pytest.MonkeyPatch) -> None:
    """review-424-r5 4: a reused root pid's children are strangers."""
    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(process_tree_module, "_snapshot", lambda: [(999, 4242, 999)])
    monkeypatch.setattr(process_tree_module.os, "kill", _recorder(signalled))
    monkeypatch.setattr(process_tree_module.os, "killpg", _recorder(signalled))
    assert kill_tree(4242) is False
    assert signalled == []


_FAKE_HELPER = """#!/usr/bin/env python3
import os
import sys

args = sys.argv[1:]
assert args[0] == "--", args
args = args[1:]
if os.path.basename(args[0]) == "sandbox-exec":
    args = args[3:]
os.execvp(args[0], args)
"""

_SETSID_CHILD = (
    "python3 -c 'import os, time; os.setsid(); print(os.getpid(), flush=True); time.sleep(30)'"
)


def fake_helper_runner(tmp_path: Path) -> ShellRunner:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    helper = tmp_path / "fake-helper"
    helper.write_text(_FAKE_HELPER, encoding="utf-8")
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
    return ShellRunner(
        helper_path=lambda: str(helper),
        home=home,
        data_dir=home / "data",
        shell_path="/bin/sh",
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
    )


def _child_pid(output: str) -> int:
    for line in output.splitlines():
        if line.strip().isdigit():
            return int(line.strip())
    raise AssertionError(f"no child pid in output: {output!r}")


async def setsid_job(runner: ShellRunner, tmp_path: Path) -> tuple[str, int]:
    """Background job, shell exited, setsid child holding stdout."""
    outcome = await runner.run(
        command=f"{_SETSID_CHILD} & echo shell-done",
        cwd=tmp_path,
        timeout_seconds=5,
        background=True,
        tainted=True,
        live=lambda: True,
        owner="chat",
    )
    assert outcome.job_id is not None
    job = runner._jobs[outcome.job_id]  # type: ignore[attr-defined]
    # Leader exit is returncode; wait() hangs on the held pipe (r3).
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while job.process.returncode is None:
            await asyncio.sleep(0.02)
    for _ in range(100):
        polled = await runner.poll(outcome.job_id, "chat")
        assert polled is not None
        if any(line.strip().isdigit() for line in polled.output.splitlines()):
            return outcome.job_id, _child_pid(polled.output)
        await asyncio.sleep(0.05)
    raise AssertionError("setsid child never printed its pid")


def assert_dead(pid: int) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.02)
    raise AssertionError(f"process {pid} is still running")


@pytest.mark.parametrize("path", ["kill", "kill_owner", "close"])
def test_a_setsid_orphan_holding_stdout_stays_live_and_reported(
    tmp_path: Path, path: str, caplog: pytest.LogCaptureFixture
) -> None:
    """review-424-r5 3: poll/kill/kill_owner/close report the orphan."""
    runner = fake_helper_runner(tmp_path)

    async def scenario() -> int:
        job_id, child = await setsid_job(runner, tmp_path)
        try:
            polled = await runner.poll(job_id, "chat")
            assert polled is not None and polled.running
            if path == "kill":
                killed = await runner.kill(job_id, "chat")
                assert killed is not None and killed.detached_may_remain
                # Finished by the kill since review-424-r6 (it frees the
                # running slot), and still reported.
                polled = await runner.poll(job_id, "chat")
                assert polled is not None and not polled.running and polled.detached_may_remain
            elif path == "kill_owner":
                await runner.kill_owner("chat")
            else:
                await runner.close()
            os.kill(child, 0)  # orphaned: the kill could not name it
            return child
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(child, 9)

    with caplog.at_level(logging.WARNING):
        child = asyncio.run(scenario())
    if path != "kill":
        assert any("detached" in record.getMessage() for record in caplog.records)
    assert_dead(child)


def test_a_setsid_child_is_killed_while_its_shell_lives(tmp_path: Path) -> None:
    """review-424-r5 3: tree kill names a setsid child via parentage."""
    runner = fake_helper_runner(tmp_path)

    async def scenario() -> int:
        outcome = await runner.run(
            command=f"{_SETSID_CHILD} & wait",
            cwd=tmp_path,
            timeout_seconds=5,
            background=True,
            tainted=True,
            live=lambda: True,
            owner="chat",
        )
        assert outcome.job_id is not None
        child = 0
        try:
            for _ in range(100):
                polled = await runner.poll(outcome.job_id, "chat")
                assert polled is not None and polled.running
                if any(line.strip().isdigit() for line in polled.output.splitlines()):
                    child = _child_pid(polled.output)
                    break
                await asyncio.sleep(0.05)
            assert child
            killed = await runner.kill(outcome.job_id, "chat")
            assert killed is not None and killed.detached_may_remain
            return child
        finally:
            if child:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(child, 9)

    assert_dead(asyncio.run(scenario()))


def test_a_synchronous_run_reports_a_setsid_orphan(tmp_path: Path) -> None:
    """review-424-r5 3: a synchronous run leaving a setsid child
    holding stdout reports a detached descendant, not a clean finish."""
    runner = fake_helper_runner(tmp_path)

    async def scenario() -> int:
        outcome = await runner.run(
            command=f"{_SETSID_CHILD} & echo shell-done",
            cwd=tmp_path,
            timeout_seconds=5,
            background=False,
            tainted=True,
            live=lambda: True,
            owner="chat",
        )
        assert outcome.exit_code == 0
        assert outcome.detached_may_remain
        return _child_pid(outcome.output)

    child = asyncio.run(scenario())
    try:
        os.kill(child, 0)  # orphaned: reported, not silently left clean
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(child, 9)
    assert_dead(child)


def test_a_legacy_event_without_detail_kind_derives_it() -> None:
    """review-424-r5 nit: legacy events derive detail kind by label."""
    legacy: JsonObject = {
        "type": "approval_requested",
        "approval_id": "approval-id",
        "category": "system_settings",
        "summary": "Run a command",
        "details": [
            {"label": "Command", "value": "rm x"},
            {"label": "Command 1/2", "value": "rm"},
            {"label": "Folder", "value": "/tmp"},
        ],
    }
    event = event_from_dict(legacy)
    assert isinstance(event, ApprovalRequested)
    assert [detail.kind for detail in event.details] == ["command", "command", "detail"]


def test_run_claude_wires_the_real_shell_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r5 nit: _run_claude builds the real ShellTools,
    shares it between registry and app, closes its runner."""
    settings = Settings.from_env({"MAX_DATA_DIR": str(tmp_path)})
    initialize_database(settings.database_path)
    seen: dict[str, object] = {}
    closed: list[ShellRunner] = []
    real_close = ShellRunner.close

    async def counting_close(runner: ShellRunner) -> None:
        closed.append(runner)
        await real_close(runner)

    def fake_registry(*args: object, **kwargs: object) -> ToolRegistry:
        seen["registry"] = kwargs.get("shell_tools")
        return ToolRegistry(())

    def fake_app(*args: object, **kwargs: object) -> FastAPI:
        seen["app"] = args[-1] if args else kwargs.get("shell_tools")
        app = FastAPI()
        app.state.run_watchers = RunWatchers()
        return app

    async def fake_serve(_settings: Settings, _app: FastAPI) -> None:
        return None

    monkeypatch.setattr(ShellRunner, "close", counting_close)
    monkeypatch.setattr(main_module, "_claude_executable", lambda: tmp_path / "claude")
    monkeypatch.setattr(main_module, "tool_registry", fake_registry)
    monkeypatch.setattr(main_module, "create_app_with_maintenance", fake_app)
    monkeypatch.setattr(main_module, "_serve", fake_serve)

    async def scenario() -> None:
        await main_module._run_claude(  # type: ignore[attr-defined]
            settings, main_module.ClaudeConfig(tmp_path)
        )

    asyncio.run(scenario())
    tools = seen["registry"]
    assert isinstance(tools, ShellTools)
    assert seen["app"] is tools
    assert {spec.name for spec in tools.registry().specs} == {
        "shell_run",
        "shell_poll",
        "shell_kill",
    }
    assert len(closed) == 1
