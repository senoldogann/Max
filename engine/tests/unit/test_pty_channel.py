"""Task 614: exercise only local pseudoterminal descriptors, not a child process."""

import os
import select
import tty

import pytest

from maxd.shell.pty_channel import MAX_PTY_TRANSFER, PtyChannel, PtyClosed
from support.waits import HANG_GUARD_SECONDS


def _ready(fd: int) -> None:
    assert select.select([fd], [], [], HANG_GUARD_SECONDS)[0] == [fd]


def test_empty_read_does_not_wait_and_closed_peer_is_eof() -> None:
    with PtyChannel.open() as channel:
        assert channel.read(256) is None
        channel.close_slave()
        assert channel.read(256) == b""
        assert channel.read(256) == b""
        with pytest.raises(PtyClosed):
            channel.write(b"hello")


def test_bidirectional_io_is_bounded_and_separate_between_pairs() -> None:
    with PtyChannel.open() as first, PtyChannel.open() as second:
        tty.setraw(first.slave_fd)
        tty.setraw(second.slave_fd)
        assert not os.get_inheritable(first.slave_fd)
        assert not os.get_inheritable(second.slave_fd)
        assert first.write(b"hello") == 5
        _ready(first.slave_fd)
        assert os.read(first.slave_fd, 5) == b"hello"
        assert select.select([second.slave_fd], [], [], 0)[0] == []

        assert os.write(first.slave_fd, b"answer") == 6
        _ready(first.master_fd)
        assert first.read(3) == b"ans"
        assert first.read(3) == b"wer"
        assert second.read(3) is None


def test_rejects_unbounded_io_and_use_after_close() -> None:
    with PtyChannel.open() as channel:
        with pytest.raises(ValueError):
            channel.read(0)
        with pytest.raises(ValueError):
            channel.read(MAX_PTY_TRANSFER + 1)
        with pytest.raises(ValueError):
            channel.write(b"x" * (MAX_PTY_TRANSFER + 1))
        assert not os.get_inheritable(channel.master_fd)
        assert not os.get_blocking(channel.master_fd)
        master, slave = channel.master_fd, channel.slave_fd
    channel.close()
    channel.close_slave()
    for fd in (master, slave):
        with pytest.raises(OSError):
            os.fstat(fd)
    with pytest.raises(PtyClosed):
        channel.read(1)
    with pytest.raises(PtyClosed):
        channel.write(b"hello")


def test_configuration_failure_closes_both_descriptors(monkeypatch: pytest.MonkeyPatch) -> None:
    master, slave = os.openpty()

    def fail(_fd: int, _blocking: bool) -> None:
        raise OSError("fixture: cannot configure descriptor")

    monkeypatch.setattr(os, "openpty", lambda: (master, slave))
    monkeypatch.setattr(os, "set_blocking", fail)
    with pytest.raises(OSError, match="cannot configure descriptor"):
        PtyChannel.open()
    for fd in (master, slave):
        with pytest.raises(OSError):
            os.fstat(fd)
