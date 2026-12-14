"""Which orphaned processes belong to a shell job (task 589).

The spawn helper starts each command with its responsibility
disclaimed, so the child it spawns (``sandbox-exec``, then ``zsh``) is
responsible for itself, and every descendant inherits that responsible
pid however it forks: a double fork plus ``setsid`` leaves the parent
chain and the process group, but not the responsible pid. That child is
the job's anchor; its pid and start time are read once, at spawn.

The kernel names the anchor only while it lives: once it has exited
(a zombie already), it answers each orphan's own pid instead, so the
sweep runs before the tree kill and holds the anchor stopped, alive,
until everything it names is gone, and kills it last. Orphans of a
command whose shell already exited name no anchor and cannot be found.

Pure selection over one process table. A pid is only reused after a
wrap, so the anchor's start time tells its owner apart: a process now
holding the anchor's pid with another start time is a stranger, and so
may be every process started from then on that names it responsible.
Only processes started between the anchor and that stranger are the
job's. A stranger that took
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


@dataclass(frozen=True, slots=True)
class OrphanTargets:
    """What one table read gives the sweep to do."""

    #: The anchor itself is in the table: hold it stopped, kill it last.
    anchor_lives: bool
    #: Every other process the anchor is responsible for.
    orphans: tuple[int, ...]


def orphan_targets(
    anchor: Anchor, table: Iterable[ProcessEntry], spared: frozenset[int]
) -> OrphanTargets:
    """Whether the anchor lives, and the orphans to kill: every other
    process naming the anchor responsible and started after it, but
    before any stranger that took the anchor's pid. ``spared`` (maxd
    and its parent) is never named."""
    entries = tuple(table)
    reused_at = min(
        (
            entry.started_us
            for entry in entries
            if entry.pid == anchor.pid and entry.started_us != anchor.started_us
        ),
        default=None,
    )
    named = tuple(
        sorted(
            entry.pid
            for entry in entries
            if entry.responsible == anchor.pid
            and entry.started_us >= anchor.started_us
            and (reused_at is None or entry.started_us < reused_at)
            and entry.pid not in spared
        )
    )
    return OrphanTargets(
        anchor_lives=anchor.pid in named,
        orphans=tuple(pid for pid in named if pid != anchor.pid),
    )
