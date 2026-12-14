"""Capture the owner's login environment once (task 321).

Split from :mod:`maxd.shell.runner` in task 589. ``zsh -lc 'env -0'``
runs through the spawn helper and a tainted sandbox profile; a timeout
kills its tree, orphans found by responsible pid included (task 589).
"""

import asyncio
from pathlib import Path

from maxd.shell.job import wait_reaped
from maxd.shell.process_tree import group_alive, kill_tree
from maxd.shell.responsible import find_anchor, sweep_orphans

_LOGIN_ENV_TIMEOUT_SECONDS = 10.0
#: Reaping bound: wait() hangs while a descendant holds stdout (r3).
KILL_WAIT_SECONDS = 2.0


class ShellUnavailableError(RuntimeError):
    """The shell cannot run: no spawn helper, or no login environment."""


def _kill_login_shell(pid: int, reaped: bool) -> None:
    """Kill a timed-out login shell's tree. Once the shell is reaped and
    its group is empty, the pid may already lead a stranger's group, so
    nothing is signalled (review-424-r7); otherwise the same reaped
    latch as every other kill path applies."""
    if reaped and not group_alive(pid):
        return
    kill_tree(pid, reaped)


def _parse(stdout: bytes) -> dict[str, str]:
    env: dict[str, str] = {}
    for entry in stdout.decode("utf-8", errors="replace").split("\0"):
        name, separator, value = entry.partition("=")
        if separator and name:
            env[name] = value
    return env


async def capture_login_env(
    helper: str, sandbox_exec: str, profile: str, shell_path: str, home: Path
) -> dict[str, str]:
    """The login environment, or why the shell is unavailable."""
    process = await asyncio.create_subprocess_exec(
        helper,
        "--",
        sandbox_exec,
        "-p",
        profile,
        shell_path,
        "-lc",
        "env -0",
        cwd=str(home),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    anchor = await asyncio.to_thread(find_anchor, process.pid)
    try:
        stdout, _stderr = await asyncio.wait_for(process.communicate(), _LOGIN_ENV_TIMEOUT_SECONDS)
    except TimeoutError as error:
        if anchor is not None:
            # Before the tree kill: macOS names a dead anchor nowhere.
            await asyncio.to_thread(sweep_orphans, anchor)
        await asyncio.to_thread(_kill_login_shell, process.pid, process.returncode is not None)
        await wait_reaped(process, KILL_WAIT_SECONDS)
        raise ShellUnavailableError(
            "The shell is unavailable: reading the login environment timed out."
        ) from error
    if process.returncode != 0:
        raise ShellUnavailableError(
            "The shell is unavailable: reading the login environment failed "
            f"(exit {process.returncode})."
        )
    return _parse(stdout)
