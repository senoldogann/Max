"""Task 614: prove Darwin's pre-execution pause with a fixed local marker."""

import os
import select
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from support.waits import HANG_GUARD_SECONDS

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires Darwin spawn suspension"),
]


@pytest.fixture(scope="module")
def spawn_fixture(tmp_path_factory: pytest.TempPathFactory) -> Path:
    binary = tmp_path_factory.mktemp("pty-readiness") / "fixed-spawn-fixture"
    source = Path(__file__).parents[1] / "fixtures" / "pty_readiness_macos.c"
    subprocess.run(
        [
            "/usr/bin/clang",
            "-std=c17",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
        ],
        check=True,
        timeout=HANG_GUARD_SECONDS,
    )
    return binary


@pytest.mark.parametrize("release", [b"G", b"X", b"", None])
def test_child_runs_only_after_the_private_release(
    spawn_fixture: Path, tmp_path: Path, release: bytes | None
) -> None:
    marker = tmp_path / "ran"
    command = [str(spawn_fixture), str(marker)]
    if release is None:
        command.append("--deadline-fixture")
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    ) as parent:
        assert parent.stdin is not None and parent.stdout is not None
        try:
            assert select.select([parent.stdout], [], [], HANG_GUARD_SECONDS)[0]
            assert parent.stdout.readline() == b"ready\n"
            assert not marker.exists()
            if release is not None:
                if release:
                    parent.stdin.write(release)
                parent.stdin.close()
            assert parent.wait(timeout=HANG_GUARD_SECONDS) == (0 if release == b"G" else 77)
            if release == b"G":
                assert marker.read_bytes() == b"ran\n"
            else:
                assert not marker.exists()
        finally:
            # Only the fresh session this fixture owns; do not address a
            # process/group after its helper has returned.
            if parent.poll() is None:
                os.killpg(parent.pid, signal.SIGKILL)
