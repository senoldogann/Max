"""Orphans found by responsible pid on a real Mac (task 589, review-424-r2).

Skipped unless ``MAX_SHELL_HELPER_PATH`` names a built MaxShellHelper,
like ``test_shell_mac.py``: the anchor is the helper's disclaimed child,
so only the real helper makes one.
"""

import asyncio
import contextlib
import os
import signal
import sys
import time
from pathlib import Path

import pytest

from maxd.shell.responsible import find_anchor, process_table
from maxd.shell.runner import SHELL_HELPER_PATH_ENV, ShellRunner
from support.waits import HANG_GUARD_SECONDS


def _missing_helper() -> str | None:
    if sys.platform != "darwin":
        return "requires macOS"
    helper = os.environ.get(SHELL_HELPER_PATH_ENV, "")
    if not helper or not Path(helper).is_file() or not os.access(helper, os.X_OK):
        return f"requires a built MaxShellHelper in {SHELL_HELPER_PATH_ENV}"
    return None


pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(_missing_helper() is not None, reason=_missing_helper() or ""),
]

#: Double fork, setsid, stdio closed: no parent chain, no group, no
#: pipe left to find it by. Only its responsible pid names the job.
_DOUBLE_FORK = """/usr/bin/perl -MPOSIX -e '
exit 0 if fork;
POSIX::setsid();
exit 0 if fork;
open STDIN, "<", "/dev/null"; open STDOUT, ">", "/dev/null"; open STDERR, ">", "/dev/null";
open my $out, ">", "{marker}.tmp"; print $out $$; close $out;
rename "{marker}.tmp", "{marker}";
exec "/bin/sleep", "300";
'; /bin/sleep 30"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_the_helper_child_is_its_own_responsible_anchor() -> None:
    """review-424-r2 item 2 (task 589): the sweep needs the disclaimed
    child; one that named MaxAgent responsible must never be an anchor."""

    async def scenario() -> None:
        process = await asyncio.create_subprocess_exec(
            os.environ[SHELL_HELPER_PATH_ENV], "--", "/bin/sleep", "5"
        )
        try:
            anchor = await asyncio.to_thread(find_anchor, process.pid)
            assert anchor is not None
            table = process_table()
            assert table is not None
            assert any(entry.pid == anchor.pid for entry in table)
            assert anchor.pid != process.pid
        finally:
            process.kill()
            await process.wait()

    asyncio.run(scenario())


def test_a_timeout_kills_a_double_forked_setsid_orphan(tmp_path: Path) -> None:
    """review-424-r2 item 2 (task 589): a double fork plus setsid with
    its stdio closed survived a synchronous run's timeout. First run on
    a real Mac (PR #531): the sweep ran after the tree kill had taken
    the anchor, and the kernel then names each orphan responsible for
    itself, so it found nothing."""
    marker = tmp_path / "orphan.pid"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    runner = ShellRunner.on_this_mac(Path.home(), data_dir)

    async def scenario() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            outcome = await runner.run(
                command=_DOUBLE_FORK.format(marker=marker),
                cwd=tmp_path,
                timeout_seconds=3,
                background=False,
                tainted=True,
                live=lambda: True,
                owner="chat",
            )
        assert outcome.timed_out

    try:
        asyncio.run(scenario())
        orphan = int(marker.read_text())
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while _alive(orphan) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not _alive(orphan)
    finally:
        if marker.exists():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(marker.read_text()), signal.SIGKILL)
