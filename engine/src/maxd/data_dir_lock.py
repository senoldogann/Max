"""One maxd per data directory, held for the life of the process.

``main()`` takes this lock before its first write: the migrations, the startup
recovery of in-flight runs and the stale system-prompt sweep all assume that no
other process serves the same data directory. ``MaxAgent`` serializes its own
launches (``apps/agent/max_agent.c``), but ``uv run maxd``, which ``AGENTS.md``
allows, does not, and a second start used to interrupt the live runs of the
engine that was already serving and delete their prompt files before it failed
to bind its port.

The file holds no content anyone reads, and it is never deleted: deleting a
lock file is a race. The OS releases the lock when the process ends, so a
refused start heals by itself once the other process is gone.
"""

import fcntl
import os
from pathlib import Path

LOCK_FILE_NAME = "maxd.lock"
LOCK_FILE_MODE = 0o600


class DataDirLock:
    """The exclusive, non-blocking lock on ``<data_dir>/maxd.lock``.

    The open descriptor is held until the object dies, which for ``main()`` is
    the end of the process; nothing closes it on purpose.
    """

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / LOCK_FILE_NAME
        self._descriptor: int | None = None

    def acquire(self) -> bool:
        """Take the lock; ``False`` when another process holds it.

        There is no waiting, no retry and no fallback: a caller that gets
        ``False`` must stop before it writes anything.
        """
        descriptor = os.open(
            self.path,
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
            LOCK_FILE_MODE,
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(descriptor)
            return False
        self._descriptor = descriptor
        return True
