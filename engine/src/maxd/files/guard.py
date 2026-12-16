"""A per-call cancel flag that a file change checks before each mutating step.

A file call waits at most ``ACCESS_TIMEOUT_SECONDS`` (``maxd.files.access``);
the worker thread can still be parked on a macOS privacy prompt after that,
and would carry on once the owner answers. The flag is set at the timeout,
and every mutating step asks it first, so nothing the model was told did
not happen takes effect later:

- :meth:`CallGuard.check` before preparatory writes (the undo journal);
- :meth:`CallGuard.commit` right before the one step that changes the
  owner's file (``os.replace``, the move to the Trash). The flag and the
  commit share a lock, so a timeout either stops the change or learns that
  it had already started, and the result says which.
"""

import threading


class CallCancelled(Exception):
    """The call timed out before this step; the step was not taken."""


class CallGuard:
    """The cancel flag of one file call, shared by the event loop and its worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = False
        self._committed = False

    def check(self) -> None:
        """Raise :class:`CallCancelled` when the call has timed out."""
        with self._lock:
            if self._cancelled:
                raise CallCancelled

    def commit(self) -> None:
        """Mark the owner's file as about to change; raise when the call has timed out."""
        with self._lock:
            if self._cancelled:
                raise CallCancelled
            self._committed = True

    def cancel(self) -> bool:
        """Stop every later step; True when the change had already started."""
        with self._lock:
            self._cancelled = True
            return self._committed
