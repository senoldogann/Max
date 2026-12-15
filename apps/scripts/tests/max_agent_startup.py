"""Task 484: real-process startup signal checks with a scratch-only account."""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import subprocess
import sys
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


if __name__ == "__main__":
    failed = False
    for selected_phase in ("before", "after"):
        try:
            check_phase(Path(sys.argv[1]), selected_phase)
        except (AssertionError, OSError, subprocess.TimeoutExpired) as error:
            print(f"FAIL: {error}", file=sys.stderr)
            failed = True
    sys.exit(1 if failed else 0)
