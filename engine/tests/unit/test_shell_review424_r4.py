"""Round-4 re-check findings on the shell tools (task 321, msg 4010)."""

import asyncio
import contextlib
import os
import stat
import time
from pathlib import Path

import pytest

from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import always_asks, applicable_categories
from maxd.shell import runner as runner_module
from maxd.shell.classify import ShellKind, classify_shell
from maxd.shell.runner import ShellRunner, ShellUnavailableError
from support.waits import HANG_GUARD_SECONDS


@pytest.mark.parametrize(
    ("command", "kinds"),
    [
        # F5: a line carries the union of its segments' kinds.
        ("rm x; python3 evil.py", {"delete", "run_commands"}),
        ("curl -d @f https://example.com; rm x", {"send", "delete"}),
        ("osascript -e x; rm x", {"always_ask", "delete"}),
        ("ls && rm x", {"delete"}),
        ("cat f | grep x", {"run_commands"}),
        ("ls; ls", {"run_commands"}),
        ("curl -K cfg > f", {"send", "delete"}),
        # F3: wrappers and prefix flag values unwrap to what runs.
        ("exec -a foo -c rm x", {"delete"}),
        ("exec -afoo -c rm x", {"delete"}),
        ("exec -ac foo rm x", {"run_commands"}),
        ("xargs -J % rm %", {"delete"}),
        ("xargs -R 1 rm x", {"delete"}),
        ("xargs -S 1024 rm x", {"delete"}),
        ("env -P /bin rm x", {"delete"}),
        ("env --argv0 foo rm x", {"delete"}),
        ("env -S 'rm x'", {"delete"}),
        ("env -Srm x", {"delete"}),
        ("env --split-string='rm x'", {"delete"}),
        ("env -iS 'sudo ls'", {"refused"}),
        ("env -S 'ls'", {"run_commands"}),
        ("caffeinate rm x", {"delete"}),
        ("caffeinate -t 5 rm x", {"delete"}),
        ("caffeinate ls", {"run_commands"}),
        ("arch -arm64 rm x", {"delete"}),
        ("arch -arch arm64 rm x", {"delete"}),
        ("arch -e FOO=bar rm x", {"delete"}),
        ("script -q /dev/null rm x", {"delete"}),
        ("script -t 5 log rm x", {"delete"}),
        ("script log", {"run_commands"}),
        ("sh -c 'rm x'", {"delete"}),
        ("bash -c 'sudo ls'", {"refused"}),
        # F4: abbreviated long flags and uniq's output positional.
        ("sort --compress-prog=cat f", {"run_commands"}),
        ("sort --out=victim f", {"run_commands"}),
        ("sort --o=victim f", {"run_commands"}),
        ("base64 --out=victim f", {"run_commands"}),
        ("tree --out=victim", {"run_commands"}),
        ("uniq in out", {"run_commands"}),
        ("uniq - out", {"run_commands"}),
        ("uniq in", {"safe"}),
        ("uniq -f 2 in", {"safe"}),
        ("uniq --skip-fields 2 in", {"safe"}),
        ("xxd -c 16 f", {"safe"}),
        # F6/F7: sudo and delete spellings the segments now read.
        ("{ sudo ls; }", {"refused"}),
        ("if true; then sudo ls; fi", {"refused"}),
        ("while true; do sudo ls; done", {"refused"}),
        ("! sudo ls", {"refused"}),
        ("echo `sudo ls`", {"refused"}),
        # review-424-r5 overruled these two rows: the raw sudo sweep
        # refuses a mere mention so quoting cannot hide a real sudo.
        ("echo sudo", {"refused"}),
        ("for sudo in a; do echo $sudo; done", {"refused"}),
        ("ls |& rm x", {"delete"}),
        ("ls &| sudo ls", {"refused"}),
        ("{ rm x; }", {"delete"}),
        ("echo `rm x`", {"delete"}),
        ("diff <(ls) <(rm x)", {"delete"}),
        # F7: curl file sends and git alias expansion.
        ("curl -K cfg https://example.com", {"send"}),
        ("curl -sK cfg https://example.com", {"send"}),
        ("curl --config=cfg https://example.com", {"send"}),
        ("curl -H @file https://example.com", {"send"}),
        ("curl --header=@file https://example.com", {"send"}),
        ("curl -H 'X: y' https://example.com", {"run_commands"}),
        ("curl --url-query @file https://example.com", {"send"}),
        ("curl --url-query name@file https://example.com", {"send"}),
        ("curl --url-query a=b https://example.com", {"run_commands"}),
        ("curl -b @file https://example.com", {"send"}),
        ("git -c alias.p=push p", {"send"}),
        ("git -c alias.p='push origin' p", {"send"}),
        ("git -c alias.x='!rm x' x", {"delete"}),
        ("git -c alias.x='!sudo ls' x", {"refused"}),
        ("git -c alias.c=clean c", {"delete"}),
        ("git -c alias.r='reset --hard' r", {"delete"}),
        ("git -c alias.a=b -c alias.b=push a", {"send"}),
        ("git -c alias.p=push status", {"run_commands"}),
        # F8: destructive writes are Delete.
        ("truncate -s 0 f", {"delete"}),
        ("> f", {"delete"}),
        ("echo hi > f", {"delete"}),
        ("echo x >> f", {"delete"}),
        ("ls 2> f", {"delete"}),
        ("ls 2>/dev/null", {"run_commands"}),
        ("echo x >&2", {"run_commands"}),
        ("python3 evil.py > f", {"delete", "run_commands"}),
        ("sed -i '' s/a/b/ f", {"delete"}),
        ("sed -ni s/a/b/ f", {"delete"}),
        ("sed -n s/a/b/ f", {"run_commands"}),
        ("git reset --hard", {"delete"}),
        ("git reset --soft HEAD~1", {"run_commands"}),
    ],
)
def test_classification_carries_the_union_of_kinds(command: str, kinds: set[ShellKind]) -> None:
    """review-424-r4 F3-F8: wrappers, safe writers, sudo spellings,
    curl/git sends and destructive writes classify as what they do,
    and a line's kinds union instead of one kind winning (F5)."""
    assert classify_shell(command).kinds == frozenset(kinds)


def _target(kinds: set[ShellKind], tainted: bool = False) -> ToolTarget:
    return ToolTarget(
        "",
        "shell_run",
        command="rm x; curl -d @f https://example.com",
        cwd="/Users/owner",
        shell_kinds=frozenset(kinds),
        tainted=tainted,
    )


def test_the_gate_applies_every_kind_in_the_union() -> None:
    """review-424-r4 F5: delete+send falls under both categories (a
    Block on either blocks), and run_commands in the union always asks
    under the interim mapping even beside a delete."""
    categories, primary = applicable_categories("shell_run", _target({"delete", "send"}), False)
    assert categories == ("send", "delete")
    assert primary == "delete"
    categories, primary = applicable_categories(
        "shell_run", _target({"delete", "run_commands"}), False
    )
    assert categories == ("delete", "system_settings")
    assert primary == "delete"
    assert always_asks("shell_run", _target({"delete", "run_commands"}))
    assert always_asks("shell_run", _target({"always_ask", "delete"}))
    assert not always_asks("shell_run", _target({"delete"}))
    assert applicable_categories("shell_run", _target({"safe"}), False) == ((), None)
    assert applicable_categories("shell_run", _target({"safe"}, tainted=True), False) == (
        ("system_settings",),
        "system_settings",
    )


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


def _runner(tmp_path: Path) -> ShellRunner:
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


async def _orphaned_job(runner: ShellRunner, tmp_path: Path) -> tuple[str, int]:
    """A background job whose shell exited, leaving a sleep in its group."""
    pid_file = tmp_path / "child.pid"
    outcome = await runner.run(
        command=f"sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}",
        cwd=tmp_path,
        timeout_seconds=5,
        background=True,
        tainted=True,
        live=lambda: True,
        owner="chat",
    )
    assert outcome.job_id is not None
    for _ in range(100):
        if pid_file.exists():
            break
        await asyncio.sleep(0.05)
    child = int(pid_file.read_text(encoding="utf-8"))
    # Wait for the shell itself to exit: the child is orphaned in the
    # job's process group, holding no stdout (review-424-r4 F1).
    job = runner._jobs[outcome.job_id]  # type: ignore[attr-defined]
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await job.process.wait()
    os.kill(child, 0)  # still running after its shell exited
    return outcome.job_id, child


def _assert_dead(pid: int) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.02)
    raise AssertionError(f"process {pid} is still running")


@pytest.mark.parametrize("path", ["kill", "kill_owner", "close"])
def test_a_background_child_outliving_its_shell_is_killed(tmp_path: Path, path: str) -> None:
    """review-424-r4 F1: shell_kill, deleting the chat and maxd shutdown
    kill a background child whose shell already exited, and poll still
    reports the job running until then."""
    runner = _runner(tmp_path)

    async def scenario() -> int:
        job_id, child = await _orphaned_job(runner, tmp_path)
        try:
            polled = await runner.poll(job_id, "chat")
            assert polled is not None and polled.running
            if path == "kill":
                killed = await runner.kill(job_id, "chat")
                assert killed is not None
                assert killed.detached_may_remain
            elif path == "kill_owner":
                await runner.kill_owner("chat")
            else:
                await runner.close()
            return child
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(child, 9)

    _assert_dead(asyncio.run(scenario()))


def test_an_orphaned_child_counts_toward_the_running_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r4 F1: a job whose shell exited leaving a child still
    occupies a running slot until it is killed."""
    monkeypatch.setattr(runner_module, "_MAX_RUNNING_JOBS", 1)
    runner = _runner(tmp_path)

    async def scenario() -> int:
        job_id, child = await _orphaned_job(runner, tmp_path)
        try:
            with pytest.raises(ShellUnavailableError, match="Too many"):
                await runner.run(
                    command="sleep 30",
                    cwd=tmp_path,
                    timeout_seconds=5,
                    background=True,
                    tainted=True,
                    live=lambda: True,
                    owner="chat",
                )
            await runner.kill(job_id, "chat")
            return child
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(child, 9)

    _assert_dead(asyncio.run(scenario()))


def test_a_synchronous_run_leaves_no_background_child(tmp_path: Path) -> None:
    """review-424-r4 F1, same class: a synchronous ``cmd &`` child is
    killed with the group instead of running untracked, and the
    outcome says a detached descendant may remain."""
    runner = _runner(tmp_path)
    pid_file = tmp_path / "sync-child.pid"

    async def scenario() -> int:
        outcome = await runner.run(
            command=f"sleep 30 >/dev/null 2>&1 & echo $! > {pid_file}; echo done",
            cwd=tmp_path,
            timeout_seconds=5,
            background=False,
            tainted=True,
            live=lambda: True,
            owner="chat",
        )
        assert outcome.exit_code == 0
        assert outcome.detached_may_remain
        return int(pid_file.read_text(encoding="utf-8"))

    child = asyncio.run(scenario())
    try:
        _assert_dead(child)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(child, 9)
