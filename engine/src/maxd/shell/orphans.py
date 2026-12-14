"""Which orphaned processes belong to a shell job (task 589).

The spawn helper starts each command with its responsibility
disclaimed, so the child it spawns (``sandbox-exec``, then ``zsh``) is
responsible for itself, and every descendant inherits that responsible
pid however it forks: a double fork plus ``setsid`` leaves the parent
chain and the process group, but not the responsible pid. That child is
the job's anchor; its pid and start time are read once, at spawn.

Pure selection over one process table. A pid is only reused after a
wrap, so the anchor's start time tells its owner apart: a process now
holding the anchor's pid with another start time is a stranger, and so
may be every process started from then on that names it responsible.
Only processes started between the anchor and that stranger are the
job's; the anchor itself is one while it lives. A stranger that took
the pid and exited again before the table was read is the case this
cannot see; it needs a full pid wrap inside the job's lifetime.
"""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Anchor:
    """The job's disclaimed child: responsible for its whole tree."""

    pid: int
    #: Start time in microseconds since the epoch, as the kernel has it.
    started_us: int


@dataclass(frozen=True, slots=True)
class ProcessEntry:
    """One live (not zombie) process in a table read."""

    pid: int
    responsible: int
    started_us: int


def orphan_targets(
    anchor: Anchor, table: Iterable[ProcessEntry], spared: frozenset[int]
) -> tuple[int, ...]:
    """The pids to kill: every process naming the anchor responsible
    and started after it, but before any stranger that took the
    anchor's pid. ``spared`` (maxd and its parent) is never named."""
    entries = tuple(table)
    reused_at = min(
        (
            entry.started_us
            for entry in entries
            if entry.pid == anchor.pid and entry.started_us != anchor.started_us
        ),
        default=None,
    )
    return tuple(
        sorted(
            entry.pid
            for entry in entries
            if entry.responsible == anchor.pid
            and entry.started_us >= anchor.started_us
            and (reused_at is None or entry.started_us < reused_at)
            and entry.pid not in spared
        )
    )
