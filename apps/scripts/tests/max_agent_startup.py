"""Task 484: real-process startup signal checks with a scratch-only account."""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path


def check_process_gone(pid_file: Path) -> None:
    pid = int(pid_file.read_text())
    try:
        # Signal 0 checks for an existing process without signalling it.
        os.kill(pid, 0)
    except ProcessLookupError:
        return
    raise AssertionError("the fake engine remains after its launcher exited")


def check_phase(scratch: Path, phase: str) -> None:
    home = scratch / f"real-{phase}"
    home.mkdir()
    cwd = scratch / f"cwd-{phase}"
    cwd.mkdir()
    engine = home / "Library/Application Support/Max/engine/.venv/bin/maxd"
    engine.parent.mkdir(parents=True)
    shutil.copy2(scratch / "fake-maxd", engine)
    os.mkfifo(home / "engine-ready", 0o600)
    preload = (
        {"DYLD_INSERT_LIBRARIES": str(scratch / "startup-timing.dylib")}
        if sys.platform == "darwin"
        else {"LD_PRELOAD": str(scratch / "startup-timing.so")}
    )
    result = subprocess.run(
        [str(scratch / "scratch-launcher")],
        cwd=cwd,
        env={
            "HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "MAX_SIGNAL_TEST_HOME": str(home),
            "MAX_SIGNAL_TEST_PHASE": phase,
            **preload,
        },
        check=False,
        timeout=13,
    )
    trace = (home / "timing").read_text() if (home / "timing").exists() else ""
    if result.returncode != -signal.SIGTERM:
        raise AssertionError(
            f"{phase}: launcher exit {result.returncode}; timing {trace!r}"
        )
    if phase == "before":
        assert trace == "before-block\n", trace
        assert not (home / "engine-pid").exists(), (
            "engine started before the signal block"
        )
        assert not (home / "engine-receipt").exists()
    else:
        assert trace == "handler-installed\nengine-ready\n", trace
        assert (home / "engine-receipt").read_text() == "SIGTERM\n"
        check_process_gone(home / "engine-pid")
    # The real child inherits this lock, even before writing its PID file.
    running_lock = home / "Library/Application Support/Max/.engine-running.lock"
    with running_lock.open("r+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert not list(cwd.iterdir()), "the launcher wrote in its current directory"
    assert (home / "Library/Logs/Max/agent.log").is_file()
    print(f"PASS: real {phase} startup signal")


def check_start_rate(scratch: Path) -> None:
    """Task 838: four starts in ten minutes log the rate and leave a push marker."""
    home = scratch / "start-rate-home"
    home.mkdir()
    engine = home / "Library/Application Support/Max/engine/.venv/bin/maxd"
    engine.parent.mkdir(parents=True)
    engine.write_text("#!/bin/sh\nexit 0\n")
    engine.chmod(0o755)
    env = {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin",
        "MAX_SIGNAL_TEST_HOME": str(home),
    }
    marker = home / "Library/Application Support/Max/engine-crash-loop"
    for count in range(1, 5):
        result = subprocess.run(
            [str(scratch / "scratch-launcher")],
            cwd=scratch,
            env=env,
            check=False,
            timeout=5,
        )
        assert result.returncode == 0, (count, result.returncode)
        if count <= 3:
            assert not marker.exists(), f"marker written after {count} starts"
        else:
            assert marker.read_text() == "4\n", marker.read_text()
    log = (home / "Library/Logs/Max/agent.log").read_text()
    rates = [line for line in log.splitlines() if "MaxAgent: start_rate " in line]
    expected = [f"MaxAgent: start_rate starts_last_10m={n} threshold=3" for n in range(1, 5)]
    assert rates == expected, rates
    ledger = home / "Library/Logs/Max/agent-starts"
    assert stat.S_IMODE(ledger.stat().st_mode) == 0o600
    assert stat.S_IMODE(marker.stat().st_mode) == 0o600
    # Old ISO UTC starts fall out of the ten-minute window; one recent still counts.
    now = datetime.now(UTC).replace(microsecond=0)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    ledger.write_text(
        f"{(now - timedelta(seconds=700)).strftime(fmt)}\n"
        f"{(now - timedelta(seconds=30)).strftime(fmt)}\n"
    )
    lines = ledger.read_text().splitlines()
    assert len(lines) == 2 and all(line.endswith("Z") and "T" in line for line in lines)
    marker.unlink()
    result = subprocess.run(
        [str(scratch / "scratch-launcher")], cwd=scratch, env=env, check=False, timeout=5
    )
    assert result.returncode == 0
    fresh = (home / "Library/Logs/Max/agent.log").read_text().splitlines()
    assert fresh[-1] == "MaxAgent: start_rate starts_last_10m=2 threshold=3"
    assert not marker.exists()
    print("PASS: launcher start rate")


if __name__ == "__main__":
    failed = False
    for selected_phase in ("before", "after"):
        try:
            check_phase(Path(sys.argv[1]), selected_phase)
        except (AssertionError, OSError, subprocess.TimeoutExpired) as error:
            print(f"FAIL: {error}", file=sys.stderr)
            failed = True
    try:
        check_start_rate(Path(sys.argv[1]))
    except (AssertionError, OSError, subprocess.TimeoutExpired) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        failed = True
    sys.exit(1 if failed else 0)
