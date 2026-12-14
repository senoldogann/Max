"""Kill a shell command's whole process tree (task 321, review-424).

The group kill alone misses a child that called ``setsid`` into its
own session and process group, so descendants are named from a ``ps``
snapshot by parentage, stopped first so none forks away mid-kill,
then killed with the group. The snapshot also names the process
group's members, so a background child whose shell already exited
(``cmd &``) is still found and verified dead even though its parent
chain is gone (review-424-r4).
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


def _targets(root: int) -> tuple[int, ...] | None:
    """Every process to kill with ``root`` in one ``ps`` snapshot, or
    ``None`` when the snapshot could not be read: ``root``'s descendants
    by parentage (so a child that called ``setsid`` is still found
    while its parent chain lives) plus the other members of ``root``'s
    process group (so a background child is still found after the
    shell exited and orphaned it, review-424-r4). ``root`` itself is
    left to the group kill."""
    try:
        snapshot = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,pgid="],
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
    group: list[int] = []
    for line in snapshot.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            pid, parent, pgid = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        children.setdefault(parent, []).append(pid)
        if pgid == root and pid != root:
            group.append(pid)
    found: list[int] = []
    queue = list(children.get(root, ())) + group
    while queue:
        pid = queue.pop()
        if pid == root or pid in found:
            continue
        found.append(pid)
        queue.extend(children.get(pid, ()))
    return tuple(found)


def group_alive(pid: int) -> bool:
    """Whether any process still sits in the group led by ``pid``.

    A background job's shell can exit while a ``cmd &`` child keeps
    running in the group; the job is running until the group is empty
    (review-424-r4). ``EPERM`` counts as alive: macOS reports it for a
    group whose exited members are not reaped yet, and a job whose
    leader was reaped has no such members of its own left."""
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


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
    (review-424), so descendants and group members are named from a
    ``ps`` snapshot, stopped first so none forks away mid-kill, then
    killed with the group; the group members are named even when the
    shell already exited and orphaned them (review-424-r4). A
    ``setsid`` descendant already orphaned before the snapshot has no
    parent chain and no group to find it by, so callers still report
    that a detached descendant may remain; this answers only whether
    a named target survived or the snapshot could not be read.
    Blocking; async callers run it in a thread.
    """
    targets = _targets(pid)
    for target in targets or ():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(target, signal.SIGSTOP)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGSTOP)
    for target in targets or ():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(target, signal.SIGKILL)
    kill_group(pid)
    if targets is None:
        return True
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if any(_alive(target) for target in targets):
            time.sleep(0.02)
            continue
        # Verify against a fresh snapshot, not only the first one: a
        # group member forked during the kill, or one the first
        # snapshot missed, is named and killed here (review-424-r4).
        remaining = _targets(pid)
        if remaining is None:
            return True
        if not remaining:
            return False
        targets = remaining
        for target in targets:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(target, signal.SIGKILL)
        kill_group(pid)
        time.sleep(0.02)
    return True
