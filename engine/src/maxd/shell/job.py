"""One shell job's state (task 321, split from the runner in review-424-r4)."""

import asyncio
import time
from dataclasses import dataclass, field

from maxd.shell.orphans import Anchor
from maxd.shell.output import OutputWindow
from maxd.shell.process_tree import group_alive


@dataclass(frozen=True, slots=True)
class ShellOutcome:
    """What one run, poll or kill reports; exit_code None while running."""

    job_id: str | None
    running: bool
    exit_code: int | None
    output: str
    seconds: float
    timed_out: bool
    detached_may_remain: bool = False


@dataclass(slots=True)
class Job:
    job_id: str
    process: asyncio.subprocess.Process
    window: OutputWindow
    reader: asyncio.Task[None]
    started: float
    #: The owning chat; only its runs may poll or kill it (r2).
    owner: str = ""
    finished_at: float | None = field(default=None)
    #: Latched once the leader exited and its group was seen empty, so
    #: the pgid is never signalled again after it could be reused (r4).
    group_gone: bool = False
    #: Latched when a kill or finish found the reader still active or
    #: a descendant unverified, so a later poll of the finished job
    #: still says a detached descendant may remain (review-424-r5).
    detached_may_remain: bool = False
    #: Latches ``group_gone`` while the pgid is still pinned (r6).
    watcher: "asyncio.Task[None] | None" = None
    #: The disclaimed child every descendant names responsible, read
    #: at spawn on macOS; ``None`` elsewhere (task 589).
    anchor: Anchor | None = None


#: How often a job's watcher checks for the leader's exit and then for
#: an empty group: a pid is not reused within this window (r6).
_WATCH_SECONDS = 0.1


def latch_group(job: Job) -> bool:
    """Whether the job's group is gone, latched the first time a reaped
    leader's group reads empty. From then on the pgid may be reused by
    an unrelated group, so nothing reads or signals it again (r6)."""
    if job.process.returncode is not None and not job.group_gone:
        job.group_gone = not group_alive(job.process.pid)
    return job.group_gone


async def watch_group(job: Job) -> None:
    """Latch ``group_gone`` as soon as the reaped leader's group is
    empty, so a later kill never takes a stranger reusing the pid for
    the job's group (review-424-r6). Ends once latched."""
    while not latch_group(job):
        await asyncio.sleep(_WATCH_SECONDS)


def needs_kill(job: Job) -> bool:
    """Whether a job has anything the tree kill can name: its leader,
    or a member of its group while the group is still the job's own.
    A descendant that left the group and only holds stdout cannot be
    named once the leader is reaped, so it is not a reason to signal a
    pid or pgid that may already be reused (r5, r6)."""
    if job.process.returncode is None:
        return True
    return not latch_group(job)


def sweepable(job: Job) -> bool:
    """Whether a kill has anything to do: something :func:`needs_kill`
    names, or orphans the job's anchor can still find (task 589)."""
    return job.anchor is not None or needs_kill(job)


async def wait_reaped(process: asyncio.subprocess.Process, seconds: float) -> bool:
    """Whether the leader exited within ``seconds``; read from
    ``returncode``, since ``process.wait()`` also waits for pipe EOF,
    which a descendant holding stdout prevents (r3, r5)."""
    deadline = time.monotonic() + seconds
    while process.returncode is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(0.02, remaining))
    return True


async def stop_tasks(jobs: list[Job]) -> None:
    """Cancel jobs' readers and watchers and wait for them to end."""
    tasks = [task for job in jobs for task in (job.reader, job.watcher) if task is not None]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def running(job: Job) -> bool:
    """Whether a job still runs: its shell, a background child the
    shell left in the process group when it exited (review-424-r4),
    or a detached descendant still holding the output pipe open.

    The reader is the witness for the last one: a ``setsid`` or
    double-forked child leaves the group, so the group reads empty
    while the child runs on; while it holds stdout the reader never
    sees EOF, and the job is live until it does (review-424-r5). A
    child that also closed its stdio leaves no witness at all; that
    limit is stated in docs/architecture/hands.md.
    """
    if job.process.returncode is None:
        return True
    # Latched before the reader check: an active reader must not keep
    # a reaped leader's pgid looking like the job's own (r6).
    group_gone = latch_group(job)
    if not job.reader.done() or not group_gone:
        return True
    if job.finished_at is None:
        job.finished_at = time.monotonic()
    return False


async def pump(stream: asyncio.StreamReader, window: OutputWindow) -> None:
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            return
        window.feed(chunk)
