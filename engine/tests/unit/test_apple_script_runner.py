"""Fake-osascript tests for the ``apple_script`` runner (task 324).

The real spawn shape, drain cap, timeout and cancellation run on
Linux against a fake executable; the real osascript and the
Automation grants are the mac-marked integration tests.
"""

import asyncio
import os
import stat
import time
from pathlib import Path

import pytest

from maxd.agent.tools.apple_script import (
    MAX_RESULT_BYTES,
    ScriptOutcome,
    error_text,
    run_osascript,
)
from support.waits import HANG_GUARD_SECONDS


def _fake_osascript(tmp_path: Path, body: str) -> str:
    fake = tmp_path / "osascript"
    fake.write_text(f"#!/usr/bin/env python3\n{body}", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    return str(fake)


def test_the_spawn_is_direct_with_the_script_as_one_argument(tmp_path: Path) -> None:
    fake = _fake_osascript(
        tmp_path,
        "import os, sys\nprint(repr(sys.argv[1:]))\nprint(os.environ.get('MAX_X', 'gone'))\n",
    )
    outcome = asyncio.run(
        run_osascript("JavaScript", "return 2 + 2", {"PATH": "/usr/bin:/bin"}, 5, fake)
    )
    assert outcome.exit_code == 0
    assert b"['-l', 'JavaScript', '-e', 'return 2 + 2']" in outcome.stdout
    assert b"gone" in outcome.stdout


def test_the_runner_kills_a_script_at_the_timeout(tmp_path: Path) -> None:
    fake = _fake_osascript(tmp_path, "import time\ntime.sleep(30)\n")
    outcome = asyncio.run(run_osascript("AppleScript", "delay 30", {}, 0.2, fake))
    assert outcome.timed_out
    assert outcome.exit_code is None


def test_the_timeout_covers_a_script_that_closes_its_pipes(tmp_path: Path) -> None:
    # Review (task 324): draining finishes at once, so the timeout
    # must also bound process.wait(), or this script runs 30 s.
    fake = _fake_osascript(tmp_path, "import os, time\nos.close(1)\nos.close(2)\ntime.sleep(30)\n")
    outcome = asyncio.run(run_osascript("AppleScript", "delay 30", {}, 0.2, fake))
    assert outcome.timed_out


def test_cancelling_the_runner_kills_the_script(tmp_path: Path) -> None:
    fake = _fake_osascript(tmp_path, "import time\ntime.sleep(30)\n")

    async def cancel() -> None:
        task = asyncio.create_task(run_osascript("AppleScript", "delay 30", {}, 30, fake))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel())


def _alive(pid: int, proc: Path) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    if not proc.is_dir():  # macOS: no /proc, the signal answer stands
        return True
    try:
        # Linux can still expose a PID as it moves from zombie (Z) to dead (X).
        stat_line = (proc / str(pid) / "stat").read_text()
        return stat_line.rsplit(") ", 1)[1].split()[0] not in {"Z", "X"}
    except (FileNotFoundError, ProcessLookupError):
        # Gone between the signal and the read: a vanished /proc entry
        # raises FileNotFoundError on open and ProcessLookupError (ESRCH)
        # on read, which is what failed in landq at 06:56 and 09:22.
        return False


@pytest.mark.parametrize(("state", "alive"), [("R", True), ("S", True), ("Z", False), ("X", False)])
def test_linux_grandchild_state(tmp_path: Path, state: str, alive: bool) -> None:
    """Task 847 (landq flake on Linux CI): Linux can report X while reaping; X reads as dead."""
    pid = os.getpid()  # A real, signalable PID; only the proc snapshot is synthetic.
    entry = tmp_path / str(pid)
    entry.mkdir()
    (entry / "stat").write_text(f"{pid} (child) {state} 1 1", encoding="utf-8")
    assert _alive(pid, tmp_path) is alive


def test_a_backgrounded_grandchild_dies_with_a_clean_exit(tmp_path: Path) -> None:
    """Tasks 324/847: a clean exit must kill background work, even while Linux reaps it."""
    # Unlike a short sleep, cat cannot finish naturally before the hang guard.
    # Hold its input open until the assertion, releasing it even if cleanup failed.
    fifo = tmp_path / "input"
    os.mkfifo(fifo)
    fake = _fake_osascript(
        tmp_path,
        "import subprocess\n"
        f"with open({str(fifo)!r}, 'rb') as source:\n"
        "    child = subprocess.Popen(['/bin/cat'], stdin=source,\n"
        "        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "if child.poll() is not None: raise RuntimeError('grandchild exited during setup')\n"
        "print(child.pid)\n",
    )
    # Open a nonblocking reader first so the writer can open before the fake starts.
    with os.fdopen(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK), "rb"), fifo.open("wb"):
        outcome = asyncio.run(run_osascript("AppleScript", "x", {}, 5, fake))
        assert outcome.exit_code == 0
        pid = int(outcome.stdout)
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        # The first observed exit is terminal: do not probe a potentially reused PID.
        while _alive(pid, Path("/proc")):
            if time.monotonic() >= deadline:
                pytest.fail(f"background grandchild {pid} survived the clean exit")
            time.sleep(0.02)


def test_the_runner_drains_output_past_the_cap(tmp_path: Path) -> None:
    fake = _fake_osascript(tmp_path, "import sys\nsys.stdout.write('x' * 100000)\n")
    outcome = asyncio.run(run_osascript("AppleScript", "x", {}, 5, fake))
    assert outcome.exit_code == 0
    assert len(outcome.stdout) == MAX_RESULT_BYTES
    assert outcome.dropped_bytes == 100000 - MAX_RESULT_BYTES


def test_theerror_text_is_capped_at_16_kb_whole() -> None:
    # Review (task 324): the cap covers head and fence, not only body.
    text = error_text(ScriptOutcome(1, b"", b"e" * (64 * 1024)))
    assert len(text.encode()) <= MAX_RESULT_BYTES


def test_an_automation_refusal_names_the_settings_pane() -> None:
    stderr = b"execution error: Not authorized to send Apple events to Notes. (-1743)"
    text = error_text(ScriptOutcome(1, b"", stderr))
    assert "-1743" in text
    assert "Privacy & Security > Automation" in text
    assert "do not retry" in text
