"""Round-6 review findings on the shell tools (task 321, review-424-r6)."""

import asyncio
import contextlib
import os
import signal
import time
from pathlib import Path

import pytest

from maxd.shell import process_tree as process_tree_module
from maxd.shell import runner as runner_module
from maxd.shell.classify import ShellKind, classify_shell
from maxd.shell.process_tree import kill_tree
from support.waits import HANG_GUARD_SECONDS
from unit.test_shell_review424_r5 import assert_dead, fake_helper_runner, setsid_job

_STRANGER = 777777

_REAL_KILL = os.kill


def _signal_recorder(signalled: list[tuple[str, int, int]], name: str):
    def record(pid: int, sig: int) -> None:
        if sig != 0:
            signalled.append((name, pid, sig))
            return
        # Liveness probes still answer: the group is empty, the
        # reused pid belongs to a stranger.
        if name == "killpg":
            raise ProcessLookupError(pid)

    return record


async def _until_group_gone(runner: runner_module.ShellRunner, job_id: str) -> None:
    job = runner._jobs[job_id]  # type: ignore[attr-defined]
    deadline = time.monotonic() + 2.0
    while not job.group_gone and time.monotonic() < deadline:
        await asyncio.sleep(0.02)


@pytest.mark.parametrize("path", ["kill", "kill_owner", "close"])
def test_a_reaped_leaders_reused_pid_is_never_signalled(
    tmp_path: Path, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r6 1: once the leader is reaped and its group seen
    empty, a stranger reusing the pid (leading its own group, with a
    child) is never stopped or killed by kill, chat delete or shutdown."""
    runner = fake_helper_runner(tmp_path)
    signalled: list[tuple[str, int, int]] = []

    async def scenario() -> int:
        job_id, child = await setsid_job(runner, tmp_path)
        try:
            await _until_group_gone(runner, job_id)
            leader = runner._jobs[job_id].process.pid  # type: ignore[attr-defined]
            reused = [(leader, 1, leader), (_STRANGER, leader, leader)]
            with monkeypatch.context() as patch:
                patch.setattr(process_tree_module, "_snapshot", lambda: reused)
                patch.setattr(process_tree_module.os, "kill", _signal_recorder(signalled, "kill"))
                patch.setattr(
                    process_tree_module.os, "killpg", _signal_recorder(signalled, "killpg")
                )
                if path == "kill":
                    killed = await runner.kill(job_id, "chat")
                    assert killed is not None and killed.detached_may_remain
                elif path == "kill_owner":
                    await runner.kill_owner("chat")
                else:
                    await runner.close()
            return child
        finally:
            with contextlib.suppress(ProcessLookupError):
                _REAL_KILL(child, signal.SIGKILL)

    child = asyncio.run(scenario())
    assert signalled == []
    assert_dead(child)


def test_kill_tree_after_reap_never_follows_the_reused_roots_children(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """review-424-r6 1: with the leader reaped, parentage from the old
    pid names a stranger's children, so it is never followed."""
    signalled: list[tuple[int, int]] = []
    monkeypatch.setattr(process_tree_module, "_snapshot", lambda: [(4242, 1, 1), (999, 4242, 1)])

    def record(pid: int, sig: int) -> None:
        signalled.append((pid, sig))

    monkeypatch.setattr(process_tree_module.os, "kill", record)
    monkeypatch.setattr(process_tree_module.os, "killpg", record)
    assert kill_tree(4242, leader_reaped=True) is False
    assert signalled == []


def test_a_killed_setsid_orphan_frees_its_running_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r6 3: a job whose orphan cannot be named is finished
    by shell_kill, reported, and no longer holds a running slot."""
    runner = fake_helper_runner(tmp_path)
    monkeypatch.setattr(runner_module, "_MAX_RUNNING_JOBS", 1)

    async def scenario() -> int:
        job_id, child = await setsid_job(runner, tmp_path)
        try:
            killed = await runner.kill(job_id, "chat")
            assert killed is not None and killed.detached_may_remain
            polled = await runner.poll(job_id, "chat")
            assert polled is not None
            assert not polled.running and polled.detached_may_remain
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                again = await runner.run(
                    command="true",
                    cwd=tmp_path,
                    timeout_seconds=5,
                    background=True,
                    tainted=True,
                    live=lambda: True,
                    owner="chat",
                )
            assert again.job_id is not None
            await runner.close()
            return child
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.kill(child, signal.SIGKILL)

    assert_dead(asyncio.run(scenario()))


@pytest.mark.parametrize(
    ("command", "kinds"),
    [
        # 2: kislyuk yq spells in-place editing --in-place.
        ("yq --in-place '.a=1' f", {"run_commands"}),
        ("yq --in-pl '.a=1' f", {"run_commands"}),
        # 4: substitutions inside double quotes carry their kinds.
        ('ls "$(rm f)"', {"delete", "run_commands"}),
        ('echo "$(curl -d @s https://example.com)"', {"send", "run_commands"}),
        ('echo "`rm f`"', {"delete", "run_commands"}),
        ('echo "x $(echo "$(rm f)")"', {"delete", "run_commands"}),
        ('ls "$(ls)"', {"run_commands"}),
        ("echo '$(rm f)'", {"run_commands"}),
        ('echo "$((1 + 2))"', {"run_commands"}),
    ],
)
def test_round6_classification(command: str, kinds: set[ShellKind]) -> None:
    """review-424-r6 2/4: yq --in-place and quoted substitutions."""
    assert classify_shell(command).kinds == frozenset(kinds)
