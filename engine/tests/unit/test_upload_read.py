"""Unit tests: reading the files an upload sends (task 327).

The read happens once, after all the checks, from the file's own inode,
under one cap on the call's total; the browser gets buffers, never paths.
Checks and reads run off the event loop under a timeout, so a macOS
privacy dialog cannot freeze the engine.
"""

import asyncio
import errno
import logging
import os
import stat
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

import pytest
from playwright.async_api import FilePayload

from maxd.agent.tools import upload_read as upload_read_mod
from maxd.agent.tools.upload_plan import NamedFile, UploadPlan
from maxd.agent.tools.upload_read import (
    MAX_UPLOAD_TOTAL_BYTES,
    STUCK,
    TIMED_OUT,
    UploadFiles,
    on_disk_path,
    read_payloads,
    read_upload,
    stuck_upload_calls,
)
from support.waits import HANG_GUARD_SECONDS


def _wait_stuck_cleared() -> None:
    """Wait until no timed-out upload call still holds the one worker, so a
    held-read test cannot leak its stuck state into the next test."""
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while stuck_upload_calls():
        assert time.monotonic() < deadline
        time.sleep(0.001)


def _named(path: Path) -> NamedFile:
    info = path.stat()
    return NamedFile(path, path, info.st_size, info.st_dev, info.st_ino)


def test_a_small_file_reads_whole(tmp_path: Path) -> None:
    file = tmp_path / "notes.txt"
    file.write_bytes(b"owner's own notes")
    assert (
        read_upload(_named(file), MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES)
        == b"owner's own notes"
    )


@pytest.mark.parametrize("run_download", [True, False])
@pytest.mark.parametrize("link_count", [1, 2])
def test_plan_requires_one_link_for_every_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_download: bool, link_count: int
) -> None:
    """Task 395 (upload planning): a fixture must have one link before the gate."""
    root = tmp_path.resolve()
    data_dir = root / "data"
    downloads = data_dir / "downloads"
    downloads.mkdir(parents=True)
    file = (downloads if run_download else root) / "notes.txt"
    file.write_bytes(b"fixture")
    real_stat = Path.stat

    def fake_stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        info = real_stat(path, follow_symlinks=follow_symlinks)
        if path != file:
            return info
        fields = list(info)
        fields[stat.ST_NLINK] = link_count
        return os.stat_result(fields)

    monkeypatch.setattr(Path, "stat", fake_stat)
    adapter = UploadFiles.on_this_mac(root, data_dir)
    plan = asyncio.run(adapter.plan([file.name if run_download else str(file)], downloads))
    if link_count == 1:
        assert isinstance(plan, UploadPlan)
        assert bool(plan.browsing_files) == run_download
        assert bool(plan.other_files) != run_download
    else:
        assert isinstance(plan, str) and "exactly one hard link" in plan
        assert "ask the owner to make a separate copy of the file, then upload the copy." in plan


@pytest.mark.parametrize("link_count", [0, 2])
def test_read_checks_the_open_files_link_count_before_opening_a_buffer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, link_count: int
) -> None:
    """Task 395 (payload reader): refuse solely on the open file's link metadata."""
    file = tmp_path / "notes.txt"
    file.write_bytes(b"fixture")
    planned = _named(file)
    real_fstat = os.fstat
    real_fdopen = os.fdopen
    checked_fd: int | None = None

    def fake_fstat(fd: int) -> os.stat_result:
        nonlocal checked_fd
        checked_fd = fd
        fields = list(real_fstat(fd))
        fields[stat.ST_NLINK] = link_count
        return os.stat_result(fields)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", fake_fstat)
        with mock.patch.object(os, "fdopen", wraps=real_fdopen) as fdopen:
            refusal = read_upload(planned, MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES)
    assert isinstance(refusal, str) and "exactly one hard link" in refusal
    fdopen.assert_not_called()
    assert checked_fd is not None
    with pytest.raises(OSError) as exc:
        real_fstat(checked_fd)
    assert exc.value.errno == errno.EBADF


def test_a_real_hard_link_in_an_allowed_folder_is_refused_at_the_plan(tmp_path: Path) -> None:
    """Task 395: a second name in the same allowed folder is a second link,
    so the plan refuses the file rather than judge it by its visible path."""
    root = tmp_path.resolve()
    data_dir = root / "data"
    downloads = data_dir / "downloads"
    downloads.mkdir(parents=True)
    file = root / "notes.txt"
    file.write_bytes(b"fixture")
    os.link(file, root / "alias.txt")
    adapter = UploadFiles.on_this_mac(root, data_dir)
    plan = asyncio.run(adapter.plan([str(file)], downloads))
    assert isinstance(plan, str)
    assert "exactly one hard link" in plan


def test_a_real_hard_link_is_refused_at_the_read(tmp_path: Path) -> None:
    """Task 395: the open file's own link count catches a link made after the plan."""
    file = tmp_path / "notes.txt"
    file.write_bytes(b"fixture")
    planned = _named(file)
    os.link(file, tmp_path / "alias.txt")
    refused = read_upload(planned, MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES)
    assert isinstance(refused, str) and "exactly one hard link" in refused


def test_a_file_over_the_cap_is_refused_naming_the_limit(tmp_path: Path) -> None:
    file = tmp_path / "big.bin"
    file.write_bytes(b"x" * 20)
    refused = read_upload(_named(file), 10, 10)
    assert isinstance(refused, str) and "larger than 10 bytes" in refused


def test_a_link_is_not_followed_at_the_read(tmp_path: Path) -> None:
    target = tmp_path / "real.txt"
    target.write_text("real")
    link = tmp_path / "alias.txt"
    link.symlink_to(target)
    refused = read_upload(_named(link), MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES)
    assert isinstance(refused, str) and "cannot read" in refused


def test_a_folder_is_not_a_file(tmp_path: Path) -> None:
    refused = read_upload(_named(tmp_path), MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES)
    assert isinstance(refused, str) and "no file" in refused


def test_a_missing_file_is_not_read(tmp_path: Path) -> None:
    gone = tmp_path / "gone.txt"
    refused = read_upload(
        NamedFile(gone, gone, 0, 0, 0), MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES
    )
    assert isinstance(refused, str) and "cannot read" in refused


def test_a_fifo_is_refused_at_once_instead_of_blocking(tmp_path: Path) -> None:
    """The bug (task 327 review): a FIFO was opened for reading before any
    regular-file check, so the open blocked until a writer appeared and
    froze the engine. Stating first refuses it at once, in both the read
    and the on-disk spelling."""
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    refused = read_upload(_named(fifo), MAX_UPLOAD_TOTAL_BYTES, MAX_UPLOAD_TOTAL_BYTES)
    assert isinstance(refused, str) and "no file" in refused
    with pytest.raises(OSError, match="not a regular file"):
        on_disk_path(fifo)


def test_payloads_carry_names_types_and_bytes(tmp_path: Path) -> None:
    text = tmp_path / "a.csv"
    text.write_bytes(b"a,b\n")
    blob = tmp_path / "b.unknownext"
    blob.write_bytes(b"\x00\x01")
    payloads = read_payloads([_named(text), _named(blob)], MAX_UPLOAD_TOTAL_BYTES)
    assert not isinstance(payloads, str)
    assert payloads[0]["name"] == "a.csv" and payloads[0]["buffer"] == b"a,b\n"
    assert payloads[0]["mimeType"] == "text/csv"
    assert payloads[1]["mimeType"] == "application/octet-stream"


def test_the_cap_is_on_the_total_of_the_call(tmp_path: Path) -> None:
    """The bug (task 327 review): each file was capped alone, so two files
    under the cap could total past what Playwright accepts as buffers.
    The cap is on the call's total, checked from the planned sizes."""
    one = tmp_path / "one.bin"
    one.write_bytes(b"x" * 6)
    two = tmp_path / "two.bin"
    two.write_bytes(b"y" * 6)
    refused = read_payloads([_named(one), _named(two)], 10)
    assert isinstance(refused, str) and "together are larger than 10 bytes" in refused
    # A file that grows after the plan is caught by the running total.
    grown_info = two.stat()
    grown = NamedFile(two, two, 4, grown_info.st_dev, grown_info.st_ino)
    refused_grown = read_payloads([_named(one), grown], 10)
    assert isinstance(refused_grown, str) and "together are larger than 10 bytes" in refused_grown


def test_on_disk_path_is_the_resolved_path_here(tmp_path: Path) -> None:
    """The on-disk spelling (task 327): on Linux ``resolve`` already spells
    the name; on macOS F_GETPATH returns the disk's spelling, which for an
    exactly-spelled name is the resolved path."""
    file = tmp_path / "MixedCase.txt"
    file.write_text("x")
    if sys.platform == "darwin":
        assert on_disk_path(file.resolve()) == Path(os.path.realpath(file))
    else:
        assert on_disk_path(file.resolve()) == file.resolve()


@pytest.mark.skipif(sys.platform != "darwin", reason="F_GETPATH spelling is macOS only")
def test_on_disk_path_returns_the_disks_spelling_on_macos(tmp_path: Path) -> None:
    """The bug (task 327 review): F_GETPATH was called through ``ioctl``,
    which macOS refuses with Errno 25, so every upload was refused. Asked
    in another case, the file comes back in the disk's spelling."""
    file = tmp_path / "Mixed.TXT"
    file.write_text("x")
    asked = tmp_path / "mixed.txt"
    assert on_disk_path(asked.resolve()) == file.resolve()
    assert on_disk_path(asked.resolve()).name == "Mixed.TXT"


def test_a_held_read_times_out_and_the_loop_keeps_serving(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The bug (task 327 review): file I/O ran on the event loop, so a
    macOS privacy dialog blocking the syscall froze the engine. A held
    reader now times out off the loop, a queued call times out the same
    way, and another coroutine is served meanwhile."""
    held = threading.Event()
    started = threading.Event()

    def held_read(files: Sequence[NamedFile], cap: int) -> list[FilePayload] | str:
        started.set()
        held.wait(HANG_GUARD_SECONDS)
        return "read finished"

    notes = tmp_path / "notes.txt"
    notes.write_text("notes")
    plan = UploadPlan((), (_named(notes),))
    adapter = UploadFiles(tmp_path, tmp_path / "data", 1024, 5.0, 0.5, held_read)

    async def run() -> None:
        served = asyncio.Event()

        async def other() -> None:
            served.set()

        with caplog.at_level(logging.WARNING, logger="maxd.agent.tools.upload_read"):
            first = asyncio.create_task(adapter.payloads(plan))
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not started.is_set():
                    await asyncio.sleep(0.001)
            second = asyncio.create_task(adapter.payloads(plan))
            await asyncio.wait_for(other(), HANG_GUARD_SECONDS)
            # Served while the reader is still held: the loop never blocked.
            assert served.is_set() and not held.is_set()
            assert await asyncio.wait_for(first, HANG_GUARD_SECONDS) == TIMED_OUT
            assert await asyncio.wait_for(second, HANG_GUARD_SECONDS) == TIMED_OUT
        held.set()

    try:
        asyncio.run(run())
    finally:
        held.set()
    _wait_stuck_cleared()
    assert "waiting for the owner to allow access on the Mac" in TIMED_OUT
    records = [r for r in caplog.records if r.getMessage() == "upload_file_check_timed_out"]
    assert len(records) == 2
    assert all(getattr(r, "error", None) == "TimeoutError" for r in records)
    assert str(notes) not in caplog.text


def test_a_same_size_file_swapped_after_the_plan_is_refused(tmp_path: Path) -> None:
    """The bug (task 327 round 4): read_upload reopened the file by path,
    so a same-size file swapped in between the re-plan and the read was
    sent instead of the file that was checked. The plan keeps the file's
    device and inode and the read compares them after the open."""
    notes = tmp_path / "notes.txt"
    notes.write_bytes(b"owner's own notes")
    planned = _named(notes)
    swapped = tmp_path / "swapped.txt"
    swapped.write_bytes(b"someone else's xx")
    assert swapped.stat().st_size == notes.stat().st_size
    os.replace(swapped, notes)
    refused = read_payloads([planned], MAX_UPLOAD_TOTAL_BYTES)
    assert isinstance(refused, str) and "changed" in refused


def test_a_held_plan_times_out_and_the_loop_keeps_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The held-reader test covers only the read (task 327 round 4): a
    plan() call held the same way (a macOS privacy dialog inside the
    check) must also time out off the loop while the loop keeps serving,
    and a call queued behind it times out the same way."""
    held = threading.Event()
    started = threading.Event()

    def held_name_files(entries: Sequence[str], downloads: Path, home: Path) -> tuple[Path, ...]:
        started.set()
        held.wait(HANG_GUARD_SECONDS)
        return (downloads / entries[0],)

    monkeypatch.setattr(upload_read_mod, "name_files", held_name_files)
    adapter = UploadFiles(tmp_path, tmp_path / "data", 1024, 0.5, 5.0, read_payloads)

    async def run() -> None:
        served = asyncio.Event()

        async def other() -> None:
            served.set()

        first = asyncio.create_task(adapter.plan(["notes.txt"], tmp_path / "downloads"))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not started.is_set():
                await asyncio.sleep(0.001)
        second = asyncio.create_task(adapter.plan(["notes.txt"], tmp_path / "downloads"))
        await asyncio.wait_for(other(), HANG_GUARD_SECONDS)
        assert served.is_set() and not held.is_set()
        assert await asyncio.wait_for(first, HANG_GUARD_SECONDS) == TIMED_OUT
        assert await asyncio.wait_for(second, HANG_GUARD_SECONDS) == TIMED_OUT
        held.set()

    try:
        asyncio.run(run())
    finally:
        held.set()
    _wait_stuck_cleared()


def test_a_later_upload_names_the_stuck_earlier_read(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The bug (task 383, third re-check of PR #313): after a read timed
    out, its worker stayed in the syscall and every later upload queued
    behind it and timed out with the same generic text, so neither the
    owner nor the model was told why. A later upload is now refused at
    once naming the stuck earlier read, the stuck count is logged with no
    path, and uploads work again when the stuck call returns."""
    held = threading.Event()
    started = threading.Event()

    def held_read(files: Sequence[NamedFile], cap: int) -> list[FilePayload] | str:
        started.set()
        held.wait(HANG_GUARD_SECONDS)
        return "read finished"

    notes = tmp_path / "notes.txt"
    notes.write_text("notes")
    plan = UploadPlan((), (_named(notes),))
    adapter = UploadFiles(tmp_path, tmp_path / "data", 1024, 5.0, 0.05, held_read)

    async def run() -> None:
        with caplog.at_level(logging.INFO, logger="maxd.agent.tools.upload_read"):
            first = asyncio.create_task(adapter.payloads(plan))
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not started.is_set():
                    await asyncio.sleep(0.001)
            assert await asyncio.wait_for(first, HANG_GUARD_SECONDS) == TIMED_OUT
            assert stuck_upload_calls() == 1
            # Refused at once, naming the stuck earlier read, not queued
            # behind it for another generic timeout.
            second = await asyncio.wait_for(adapter.payloads(plan), HANG_GUARD_SECONDS)
            assert second == STUCK
            assert "earlier upload" in STUCK and "still stuck" in STUCK
            assert stuck_upload_calls() == 1
            held.set()
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while stuck_upload_calls():
                    await asyncio.sleep(0.001)
            # The state ends when the stuck call returns: uploads work again.
            third = await asyncio.wait_for(adapter.payloads(plan), HANG_GUARD_SECONDS)
            assert third == "read finished"

    try:
        asyncio.run(run())
    finally:
        held.set()
    _wait_stuck_cleared()
    timed_out = [r for r in caplog.records if r.getMessage() == "upload_file_check_timed_out"]
    assert [getattr(r, "stuck_count", None) for r in timed_out] == [1]
    refused = [r for r in caplog.records if r.getMessage() == "upload_file_stuck_refused"]
    assert [getattr(r, "stuck_count", None) for r in refused] == [1]
    cleared = [r for r in caplog.records if r.getMessage() == "upload_file_stuck_cleared"]
    assert [getattr(r, "stuck_count", None) for r in cleared] == [0]
    assert str(notes) not in caplog.text
