"""The taint marks of one file call (task 322, F4): an adapter over the store.

It runs in the file call's worker thread. In the workspace it looks up
whether a file it opens was written by a tainted conversation, recording
that it touched one (the caller then taints its own conversation), and
stamps a file it writes when the conversation is tainted or the new text
carries marked text forward (an edit, an undo). Outside the workspace it
does nothing: every read there taints anyway.
"""

import os
from pathlib import Path

from maxd.store.file_taint import FileIdentity, FileTaintStore


def identity_of(status: os.stat_result) -> FileIdentity:
    return FileIdentity(status.st_dev, status.st_ino)


class CallMarks:
    """One call's view of the marks; ``touched`` says it opened a marked file."""

    def __init__(self, store: FileTaintStore, path: Path, workspace: bool, tainted: bool) -> None:
        self._store = store
        self._path = path
        self._workspace = workspace
        self._tainted = tainted
        self.touched = False

    def marked(self, identities: tuple[FileIdentity, ...]) -> bool:
        """Whether any of ``identities`` is marked; it records the touch. Blocking."""
        if not self._workspace:
            return False
        found = self._store.any_marked(identities)
        self.touched = self.touched or found
        return found

    def stamp(self, status: os.stat_result, carried: bool) -> None:
        """Mark the file about to take the name when this call's text is tainted. Blocking."""
        if self._workspace and (self._tainted or carried):
            self._store.mark(identity_of(status), self._path)
