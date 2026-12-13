"""Background shell jobs, followed with ``shell_poll`` and stopped with ``shell_kill``.

A synchronous run is capped near 100 s so it fits the MCP tool timeout
after a late approval. Longer work starts here: the job keeps running
after the call returns, its output in the same bounded window, and it is
killed at its own limit, by ``shell_kill``, or when the engine stops.
"""

import asyncio
import contextlib
import signal
from dataclasses import dataclass

from maxd.hands.output import OutputWindow
from maxd.hands.runner import (
    STOP_GRACE_SECONDS,
    Ended,
    Running,
    finish,
    kill_group,
    signal_group,
    terminate_group,
)

#: Jobs running at once.
MAX_RUNNING_JOBS = 4
#: Ended jobs kept for a last poll; the oldest goes first.
MAX_KEPT_JOBS = 16


class JobLimitError(RuntimeError):
    """Too many jobs are running."""


@dataclass
class ShellJob:
    """One background command. ``ended`` is set once it has ended."""

    job_id: str
    command: str
    #: Whether the job's output taints the conversation that reads it.
    taints: bool
    window: OutputWindow
    limit_seconds: float
    running: Running
    watcher: asyncio.Task[Ended]


@dataclass(frozen=True, slots=True)
class JobView:
    """What a poll sees: the output so far and, once ended, how."""

    job_id: str
    taints: bool
    output: str
    ended: Ended | None
    limit_seconds: float


def view(job: ShellJob) -> JobView:
    ended = job.watcher.result() if job.watcher.done() and not job.watcher.cancelled() else None
    return JobView(job.job_id, job.taints, job.window.render(), ended, job.limit_seconds)


class ShellJobs:
    """The engine's background jobs, keyed by an unguessable id."""

    def __init__(self) -> None:
        self._jobs: dict[str, ShellJob] = {}

    def _running(self) -> int:
        return sum(1 for job in self._jobs.values() if not job.watcher.done())

    def _trim(self) -> None:
        ended = [job_id for job_id, job in self._jobs.items() if job.watcher.done()]
        for job_id in ended[: max(0, len(ended) - MAX_KEPT_JOBS)]:
            del self._jobs[job_id]

    def has_room(self) -> bool:
        return self._running() < MAX_RUNNING_JOBS

    def add(
        self, job_id: str, command: str, taints: bool, running: Running, limit_seconds: float
    ) -> None:
        if not self.has_room():
            terminate_group(running.process.pid)
            raise JobLimitError(f"{MAX_RUNNING_JOBS} background jobs are already running")
        watcher = asyncio.create_task(finish(running, limit_seconds))
        self._jobs[job_id] = ShellJob(
            job_id, command, taints, running.window, limit_seconds, running, watcher
        )
        self._trim()

    def poll(self, job_id: str) -> JobView | None:
        job = self._jobs.get(job_id)
        return view(job) if job is not None else None

    async def kill(self, job_id: str) -> JobView | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if not job.watcher.done():
            terminate_group(job.running.process.pid)
            with contextlib.suppress(asyncio.CancelledError):
                await job.watcher
        return view(job)

    async def close(self) -> None:
        """Stop every running job, for the engine's shutdown: SIGTERM, the
        grace, then SIGKILL, awaited here because the loop may stop next."""
        running = [job for job in self._jobs.values() if not job.watcher.done()]
        for job in running:
            signal_group(job.running.process.pid, signal.SIGTERM)
        if running:
            await asyncio.sleep(STOP_GRACE_SECONDS)
        for job in running:
            kill_group(job.running.process.pid)
            job.watcher.cancel()
        for job in self._jobs.values():
            with contextlib.suppress(asyncio.CancelledError):
                await job.watcher
