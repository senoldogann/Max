"""Kill a shell command's whole process tree (task 321, review-424).

The group kill alone misses a child that called ``setsid`` into its
own session and process group, so descendants are named from a ``ps``
snapshot by parentage, stopped first so none forks away mid-kill,
then killed with the group. The snapshot also names the process
group's members, so a background child whose shell already exited
(``cmd &``) is still found and verified dead even though its parent
chain is gone (review-424-r4). The group is signalled only while a
fresh snapshot still shows a member of it: once the leader is reaped
and the group is empty its pgid may already belong to an unrelated
group, and signalling it could kill strangers (review-424-r5).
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


def _snapshot() -> list[tuple[int, int, int]] | None:
    """One ``ps`` snapshot of (pid, ppid, pgid), or ``None`` when it
    could not be read."""
    try:
        result = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,pgid="],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    rows: list[tuple[int, int, int]] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            rows.append((int(parts[0]), int(parts[1]), int(parts[2])))
        except ValueError:
            continue
    return rows


def _targets(
    root: int, rows: list[tuple[int, int, int]], parentage: bool, group: bool
) -> tuple[tuple[int, ...], bool]:
    """What to kill with ``root`` in one snapshot, and whether the
    snapshot still shows a member of ``root``'s process group.

    Targets are ``root``'s descendants by parentage (so a child that
    called ``setsid`` is still found while its parent chain lives)
    plus the other members of ``root``'s process group (so a
    background child is still found after the shell exited and
    orphaned it, review-424-r4). ``root`` itself is left to the
    group kill. The group-member answer gates every ``killpg``:
    with the leader reaped and the group empty, the pgid may have
    been reused by an unrelated group (review-424-r5). ``parentage``
    is False once the leader is reaped (its pid may name a stranger
    that is present in the snapshot), and ``group`` is False once the
    group was seen empty (its pgid may lead a stranger's group, r6).
    """
    children: dict[int, list[int]] = {}
    members: list[int] = []
    group_has_member = False
    root_present = parentage and any(pid == root for pid, _parent, _pgid in rows)
    for pid, parent, pgid in rows:
        children.setdefault(parent, []).append(pid)
        if group and pgid == root:
            group_has_member = True
            if pid != root:
                members.append(pid)
    found: list[int] = []
    # Descendants by parentage count only while root itself is in
    # the snapshot: a dead root's pid may be reused, and its new
    # owner's children are strangers (review-424-r5). Group members
    # are still named after the leader exited (r4).
    queue = (list(children.get(root, ())) if root_present else []) + members
    while queue:
        pid = queue.pop()
        if pid == root or pid in found:
            continue
        found.append(pid)
        queue.extend(children.get(pid, ()))
    return tuple(found), group_has_member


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


def kill_tree(pid: int, leader_reaped: bool = False) -> bool:
    """Kill ``pid``'s whole tree; True when a detached descendant may remain.

    The group kill alone misses a child that called ``setsid``
    (review-424), so descendants and group members are named from a
    ``ps`` snapshot, stopped first so none forks away mid-kill, then
    killed with the group; the group members are named even when the
    shell already exited and orphaned them (review-424-r4). The group
    itself is signalled only while the fresh snapshot still shows a
    member of it: a reaped leader with an empty group leaves a pgid
    that may already name an unrelated group, so it is never
    signalled again (review-424-r5). A ``setsid`` descendant already
    orphaned before the snapshot has no parent chain and no group to
    find it by, so callers still report that a detached descendant
    may remain; this answers only whether a named target survived or
    the snapshot could not be read. Blocking; async callers run it in
    a thread.

    ``leader_reaped`` says the caller saw the leader reaped while its
    group was still non-empty: the group is still the job's own, but
    the leader's pid may be reused, so its parentage is not followed.
    Parentage is followed only in the first snapshot (the group kill
    takes the leader with it), and once a snapshot shows the group
    empty its pgid is never read or signalled again (review-424-r6).
    """
    rows = _snapshot()
    if rows is None:
        # Nothing can be verified, so nothing is signalled: the
        # group may already be a reused pgid (review-424-r5).
        return True
    targets, group_open = _targets(pid, rows, parentage=not leader_reaped, group=True)
    for target in targets:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(target, signal.SIGSTOP)
    if group_open:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGSTOP)
    for target in targets:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(target, signal.SIGKILL)
    if group_open:
        kill_group(pid)
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if any(_alive(target) for target in targets):
            time.sleep(0.02)
            continue
        # Verify against a fresh snapshot, not only the first one: a
        # group member forked during the kill, or one the first
        # snapshot missed, is named and killed here (review-424-r4).
        # The group is signalled again only while that snapshot
        # still shows a member of it (review-424-r5).
        rows = _snapshot()
        if rows is None:
            return True
        remaining, group_open = _targets(pid, rows, parentage=False, group=group_open)
        if not remaining:
            return False
        targets = remaining
        for target in targets:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(target, signal.SIGKILL)
        if group_open:
            kill_group(pid)
        time.sleep(0.02)
    return True
