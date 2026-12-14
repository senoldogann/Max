"""One shell job's state (task 321, split from the runner in review-424-r4)."""

import asyncio
import time
from dataclasses import dataclass, field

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


def running(job: Job) -> bool:
    """Whether a job still runs: its shell, or a background child the
    shell left in the process group when it exited (review-424-r4)."""
    if job.process.returncode is None:
        return True
    if job.group_gone:
        return False
    if group_alive(job.process.pid):
        return True
    job.group_gone = True
    if job.finished_at is None:
        job.finished_at = time.monotonic()
    return False


async def pump(stream: asyncio.StreamReader, window: OutputWindow) -> None:
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            return
        window.feed(chunk)
