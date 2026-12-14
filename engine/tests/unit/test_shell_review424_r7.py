"""Round-7 review findings on the shell tools (task 621, review-424-r7)."""

import asyncio
import contextlib
import os
import signal
import stat
import time
from pathlib import Path

import pytest

from maxd.shell import login_env as login_env_module
from maxd.shell import process_tree as process_tree_module
from maxd.shell.classify import ShellKind, classify_shell
from maxd.shell.runner import ShellRunner, ShellUnavailableError
from support.waits import HANG_GUARD_SECONDS
from unit.test_shell_review424_r5 import assert_dead, fake_helper_runner

_STRANGER = 777777

_REAL_KILL = os.kill

#: A login shell that leaves a ``setsid`` daemon holding its stdout,
#: then exits: ``communicate()`` never sees EOF (review-424-r7 1).
_LOGIN_SHELL = """#!/usr/bin/env python3
import os
import sys
import time

if os.fork() == 0:
    os.setsid()
    with open(MARKER, "w") as marker:
        marker.write(str(os.getpid()))
    time.sleep(30)
    os._exit(0)
sys.stdout.write("HOME=/h\\0")
sys.stdout.flush()
"""


def _login_runner(tmp_path: Path, marker: Path) -> ShellRunner:
    fake_helper_runner(tmp_path)  # writes tmp_path / "fake-helper"
    shell = tmp_path / "login-shell"
    shell.write_text(_LOGIN_SHELL.replace("MARKER", repr(str(marker))), encoding="utf-8")
    shell.chmod(shell.stat().st_mode | stat.S_IXUSR)
    return ShellRunner(
        helper_path=lambda: str(tmp_path / "fake-helper"),
        home=tmp_path / "home",
        data_dir=tmp_path / "home" / "data",
        shell_path=str(shell),
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env=None,
    )


def _recorder(signalled: list[tuple[str, int, int]], name: str):
    def record(pid: int, sig: int) -> None:
        if sig != 0:
            signalled.append((name, pid, sig))
            return
        if name == "killpg":
            raise ProcessLookupError(pid)  # the reaped shell's group is empty

    return record


def test_a_timed_out_login_shell_never_signals_its_reused_pid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r7 1: the login-environment timeout killed a reaped
    shell's pid without the reaped latch, so a stranger reusing it (and
    its child) was stopped and killed."""
    marker = tmp_path / "daemon.pid"
    runner = _login_runner(tmp_path, marker)
    signalled: list[tuple[str, int, int]] = []
    monkeypatch.setattr(login_env_module, "_LOGIN_ENV_TIMEOUT_SECONDS", 0.5)

    spawned: list[int] = []

    def reused() -> list[tuple[int, int, int]]:
        # The shell's old pid now leads a stranger's group.
        pid = spawned[0]
        return [(pid, 1, pid), (_STRANGER, pid, pid)]

    real_exec = asyncio.create_subprocess_exec

    async def spawn(*args: object, **kwargs: object) -> asyncio.subprocess.Process:
        process = await real_exec(*args, **kwargs)  # type: ignore[arg-type]
        spawned.append(process.pid)
        return process

    monkeypatch.setattr(login_env_module.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(process_tree_module, "_snapshot", reused)
    monkeypatch.setattr(process_tree_module.os, "kill", _recorder(signalled, "kill"))
    monkeypatch.setattr(process_tree_module.os, "killpg", _recorder(signalled, "killpg"))

    async def scenario() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            with pytest.raises(ShellUnavailableError):
                await runner._environment(str(tmp_path / "fake-helper"))  # type: ignore[attr-defined]

    try:
        asyncio.run(scenario())
    finally:
        monkeypatch.undo()
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        daemon = int(marker.read_text())
        with contextlib.suppress(ProcessLookupError):
            _REAL_KILL(daemon, signal.SIGKILL)
        assert_dead(daemon)
    assert signalled == []


@pytest.mark.parametrize(
    ("reaped", "alive", "calls"),
    [
        (True, False, []),
        (True, True, [(4242, True)]),
        (False, False, [(4242, False)]),
    ],
)
def test_the_login_shell_kill_uses_the_reaped_latch(
    monkeypatch: pytest.MonkeyPatch,
    reaped: bool,
    alive: bool,
    calls: list[tuple[int, bool]],
) -> None:
    """review-424-r7 1: skip when reaped with an empty group, otherwise
    pass the reaped flag on like every other kill path."""
    seen: list[tuple[int, bool]] = []

    def group_alive(_pid: int) -> bool:
        return alive

    def kill_tree(pid: int, leader_reaped: bool) -> None:
        seen.append((pid, leader_reaped))

    monkeypatch.setattr(login_env_module, "group_alive", group_alive)
    monkeypatch.setattr(login_env_module, "kill_tree", kill_tree)
    login_env_module._kill_login_shell(4242, reaped)  # type: ignore[attr-defined]
    assert seen == calls


@pytest.mark.parametrize(
    ("command", "kinds"),
    [
        # ANSI-C quotes honour backslash escapes.
        ("ls $'\\'' ; rm f", {"delete"}),
        ("echo $'\\'' $(rm f)", {"delete", "run_commands"}),
        ("echo $'\\'' $(curl -d @s https://example.com)", {"send", "run_commands"}),
        ("$'rm' f", {"delete"}),
        ("echo $'\\'' '$(rm f)'", {"run_commands"}),
        # Escaped nested backticks run their body.
        ("echo `echo \\`rm f\\``", {"delete", "run_commands"}),
        # A here-doc inside a substitution hides the closing paren.
        ("echo $(cat <<E\n)\nE\nrm f)", {"delete", "run_commands"}),
        ("echo `cat <<E\nx\nE\n` \nrm f", {"delete", "run_commands"}),
        # Commands on separate lines are separate segments.
        ("ls\nrm f", {"delete"}),
    ],
)
def test_round7_classification(command: str, kinds: set[ShellKind]) -> None:
    """review-424-r7 2: ANSI-C quotes, escaped nested backticks and
    here-docs inside substitutions no longer hide a command's label."""
    assert classify_shell(command).kinds == frozenset(kinds)
