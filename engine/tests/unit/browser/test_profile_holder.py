"""Who holds a Chrome profile (task 715).

A ``SingletonLock`` left by a crashed Chrome names a pid; once that
pid is reused by an unrelated process, the lock read as held until
that process quit or the machine rebooted. The holder is now only a
live pid that is a Chrome process, or a live pid on this host whose
executable cannot be read; a lock naming another host is stale.
"""

import os
import socket
from pathlib import Path

import pytest

from maxd.browser.profile import holder
from maxd.browser.profile.holder import profile_holder_pid

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OTHER = "/usr/bin/python3"


def _lock(tmp_path: Path, hostname: str) -> Path:
    (tmp_path / "SingletonLock").symlink_to(f"{hostname}-{os.getpid()}")
    return tmp_path


def _executable(monkeypatch: pytest.MonkeyPatch, path: str | None) -> None:
    def executable(pid: int) -> str | None:
        return path

    monkeypatch.setattr(holder, "_process_executable", executable, raising=False)


def test_a_reused_pid_does_not_hold_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _executable(monkeypatch, OTHER)
    assert profile_holder_pid(_lock(tmp_path, socket.gethostname())) is None


def test_a_lock_from_another_host_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _executable(monkeypatch, OTHER)
    assert profile_holder_pid(_lock(tmp_path, "another-host")) is None


def test_a_chrome_pid_holds_the_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _executable(monkeypatch, CHROME)
    assert profile_holder_pid(_lock(tmp_path, socket.gethostname())) == os.getpid()
    # The hostname changed while Chrome runs: the Chrome pid still holds.
    other = tmp_path / "other"
    other.mkdir()
    assert profile_holder_pid(_lock(other, "another-host")) == os.getpid()


def test_an_unreadable_executable_on_this_host_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _executable(monkeypatch, None)
    assert profile_holder_pid(_lock(tmp_path, socket.gethostname())) == os.getpid()
