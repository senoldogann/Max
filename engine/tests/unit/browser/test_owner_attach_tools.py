"""The owner-mode identity check runs ``ps`` and ``lsof`` by absolute path.

Found in review 413 r3: both were found through PATH, whose first entries
are user-writable, and macOS ``ps`` cut the command at 79 characters when
piped, refusing a Chrome started with a long ``--user-data-dir``.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from maxd.browser.driver import attach


def _recording_run(calls: list[list[str]]) -> object:
    def run(args: Sequence[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        return subprocess.CompletedProcess(list(args), 0, "", "")

    return run


def _no_proc_entry(_self: Path) -> bytes:
    return b""


def test_ps_runs_by_absolute_path_with_unlimited_width(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(attach.Path, "read_bytes", _no_proc_entry)
    monkeypatch.setattr(attach.subprocess, "run", _recording_run(calls))
    assert attach._process_command(4242) is None  # pyright: ignore[reportPrivateUsage]
    assert calls[0][:2] == ["/bin/ps", "-ww"]


def test_lsof_runs_by_absolute_path(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(attach.subprocess, "run", _recording_run(calls))
    assert attach._listen_addresses(4242, 9222) == ()  # pyright: ignore[reportPrivateUsage]
    assert calls[0][0] == "/usr/sbin/lsof"
