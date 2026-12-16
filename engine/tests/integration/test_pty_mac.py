"""Task 614: real helper terminal attachment on an isolated macOS CI runner."""

import asyncio
import os
import select
import subprocess
import sys
import time
import tty
from pathlib import Path

import pytest

from maxd.shell.pty_channel import PtyChannel
from maxd.shell.pty_host import open_echo_host
from maxd.shell.pty_session import PtySessionUnavailable
from maxd.shell.runner import SHELL_HELPER_PATH_ENV
from maxd.shell.sandbox import SANDBOX_EXEC, sandbox_profile
from support.waits import HANG_GUARD_SECONDS

_HELPER = os.environ.get(SHELL_HELPER_PATH_ENV, "")
pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(
        sys.platform != "darwin" or not _HELPER or not os.access(_HELPER, os.X_OK),
        reason="requires macOS and the built MaxShellHelper",
    ),
]

_TERMINAL_PROBE = """
import asyncio
import os
assert all(os.isatty(fd) for fd in (0, 1, 2))
with open("/dev/tty", "rb", buffering=0) as tty:
    assert os.tcgetpgrp(tty.fileno()) == os.tcgetpgrp(0) == os.getpgrp()
    assert os.getsid(0) == os.getpgid(0)
    print("ready", flush=True)
    assert tty.readline() == b"hello\\n"
print("reply", flush=True)
"""


def _command(tmp_path: Path, probe: str) -> list[str]:
    profile = sandbox_profile(tmp_path, tmp_path / "max", (), tainted=True)
    return [_HELPER, "--pty", "--", SANDBOX_EXEC, "-p", profile, sys.executable, "-c", probe]


def _wait_for(channel: PtyChannel, marker: bytes) -> bytes:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    seen = bytearray()
    while marker not in seen and len(seen) < 4096:
        remaining = max(0.0, deadline - time.monotonic())
        assert select.select([channel.master_fd], [], [], remaining)[0]
        chunk = channel.read(512)
        assert chunk != b"", bytes(seen)
        if chunk is not None:
            seen.extend(chunk)
    assert marker in seen, bytes(seen)
    return bytes(seen)


def test_native_helper_attaches_a_controlling_terminal(tmp_path: Path) -> None:
    with PtyChannel.open() as pair:
        slave = pair.slave_fd
        with subprocess.Popen(
            _command(tmp_path, _TERMINAL_PROBE),
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
            env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        ) as child:
            pair.close_slave()
            try:
                _wait_for(pair, b"ready")
                assert pair.write(b"hello\n") == 6
                _wait_for(pair, b"reply")
                assert child.wait(timeout=HANG_GUARD_SECONDS) == 0
            finally:
                # A fixture failure must close the terminal before waiting.
                pair.close()
                if child.poll() is None:
                    child.kill()


def test_native_helper_refuses_pipe_in_pty_mode(tmp_path: Path) -> None:
    result = subprocess.run(
        _command(tmp_path, "print('unexpected child')"),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        start_new_session=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        timeout=HANG_GUARD_SECONDS,
        check=False,
    )
    assert result.returncode == 71
    assert b"terminal" in result.stderr
    assert b"unexpected child" not in result.stdout


def test_dormant_host_stops_and_reaps_the_real_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    processes: list[asyncio.subprocess.Process] = []
    spawn = asyncio.create_subprocess_exec

    async def observed_spawn(*args: str, **kwargs: object) -> asyncio.subprocess.Process:
        slave = kwargs["stdin"]
        assert isinstance(slave, int)
        tty.setraw(slave)
        child = await spawn(*args, **kwargs)  # type: ignore[arg-type]
        processes.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", observed_spawn)

    async def scenario() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            session = await open_echo_host(
                _HELPER,
                tmp_path,
                tmp_path / "max",
                owner_run="r",
                live=lambda: True,
                approved=lambda: True,
            )
            try:
                assert session.write("r", b"hello\n") == 6
                output = bytearray()
                while b"hello\n" not in output:
                    chunk = session.read("r", 512)
                    if chunk is None:
                        await asyncio.sleep(0.01)
                        continue
                    assert chunk and len(output) < 4096, bytes(output)
                    output.extend(chunk)
            finally:
                await session.close()
            # 143 means the helper waited for its SIGTERM'd child.
            assert len(processes) == 1 and processes[0].returncode == 143
            with pytest.raises(PtySessionUnavailable):
                session.write("r", b"no")

    asyncio.run(scenario())
