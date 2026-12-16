"""Nonblocking, bounded PTY descriptor transport; this module launches no process."""

import errno
import os
from typing import Self

MAX_PTY_TRANSFER = 16 * 1024


class PtyClosed(RuntimeError):
    """The terminal or its peer no longer accepts this operation."""


class PtyChannel:
    """Own both ends of a local PTY until closed.

    The descriptor properties are borrowed; callers must not close them.
    A future process adapter can give the slave to its supervised child,
    then close the parent's copy. Terminal mode belongs to that adapter.
    """

    def __init__(self, master: int, slave: int) -> None:
        self._master: int | None = master
        self._slave: int | None = slave
        self._eof = False

    @classmethod
    def open(cls) -> Self:
        master, slave = os.openpty()
        channel = cls(master, slave)
        try:
            # openpty returns non-inheritable descriptors. Only the master
            # is nonblocking; the eventual child must control its own I/O.
            os.set_blocking(master, False)
        except OSError:
            channel.close()
            raise
        return channel

    @property
    def master_fd(self) -> int:
        if self._master is None:
            raise PtyClosed("Terminal transport is closed.")
        return self._master

    @property
    def slave_fd(self) -> int:
        if self._slave is None:
            raise PtyClosed("Terminal slave is closed.")
        return self._slave

    def read(self, limit: int) -> bytes | None:
        """Read one bounded chunk: None means would block; b"" means EOF."""
        if not 1 <= limit <= MAX_PTY_TRANSFER:
            raise ValueError(f"Read limit must be between 1 and {MAX_PTY_TRANSFER} bytes.")
        master = self.master_fd
        if self._eof:
            return b""
        try:
            chunk = os.read(master, limit)
        except BlockingIOError:
            return None
        except OSError as error:
            if error.errno != errno.EIO:
                raise
            # A PTY master may report a vanished slave as EIO.
            chunk = b""
        if not chunk:
            self._eof = True
        return chunk

    def write(self, data: bytes) -> int:
        """Return bytes accepted; never queue or block on the unwritten suffix."""
        if len(data) > MAX_PTY_TRANSFER:
            raise ValueError(f"Write exceeds {MAX_PTY_TRANSFER} bytes.")
        master = self.master_fd
        if self._eof:
            raise PtyClosed("Terminal peer is closed.")
        try:
            return os.write(master, data)
        except BlockingIOError:
            return 0
        except OSError as error:
            if error.errno != errno.EIO:
                raise
            self._eof = True
            raise PtyClosed("Terminal peer is closed.") from error

    def close_slave(self) -> None:
        slave, self._slave = self._slave, None
        if slave is not None:
            os.close(slave)

    def close(self) -> None:
        master, self._master = self._master, None
        try:
            if master is not None:
                os.close(master)
        finally:
            self.close_slave()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
