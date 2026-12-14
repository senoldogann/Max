"""Kill a shell command's whole process tree (task 321, review-424).

The group kill alone misses a child that called ``setsid`` into its
own session and process group, so descendants are named from a ``ps``
snapshot by parentage, stopped first so none forks away mid-kill,
then killed with the group.
"""

import contextlib
import os
import signal
import subprocess
import time


def kill_group(pid: int) -> None:
    """SIGKILL the process group led by ``pid``. A group with nothing
    left alive needs no signal: Linux reports ESRCH, macOS EPERM while
    its exited members are not reaped yet (ported from Dot)."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


def _descendants(root: int) -> tuple[int, ...] | None:
    """Every descendant of ``root`` in one ``ps`` snapshot, or ``None``
    when the snapshot could not be read. Parentage, not process group
    or session, is what the snapshot reads, so a child that called
    ``setsid`` is still found while its parent chain lives."""
    try:
        snapshot = subprocess.run(
            ["ps", "-axo", "pid=,ppid="],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if snapshot.returncode != 0:
        return None
    children: dict[int, list[int]] = {}
    for line in snapshot.stdout.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            pid, parent = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        children.setdefault(parent, []).append(pid)
    found: list[int] = []
    queue = list(children.get(root, ()))
    while queue:
        pid = queue.pop()
        if pid == root or pid in found:
            continue
        found.append(pid)
        queue.extend(children.get(pid, ()))
    return tuple(found)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def kill_tree(pid: int) -> bool:
    """Kill ``pid``'s whole tree; True when a detached descendant may remain.

    The group kill alone misses a child that called ``setsid``
    (review-424), so descendants are named from a ``ps`` snapshot,
    stopped first so none forks away mid-kill, then killed with the
    group. A descendant already orphaned before the snapshot has no
    parent chain to find, so callers still report that a detached
    descendant may remain; this answers only whether a named
    descendant survived or the snapshot could not be read.
    Blocking; async callers run it in a thread.
    """
    descendants = _descendants(pid)
    for target in descendants or ():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(target, signal.SIGSTOP)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGSTOP)
    for target in descendants or ():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(target, signal.SIGKILL)
    kill_group(pid)
    if descendants is None:
        return True
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if not any(_alive(target) for target in descendants):
            return False
        time.sleep(0.02)
    return any(_alive(target) for target in descendants)
