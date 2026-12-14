"""Resolve and read the files an upload sends, off the event loop (task 327).

The tool names files; this adapter resolves them on disk, judges them with
``upload_plan``, and after the gate reads each file once, from its own
inode, under one cap on the total, handing the browser buffers, never
paths, so a swap of the path after the checks cannot change what the page
gets. The on-disk spelling of a path comes from the disk itself on macOS,
where names are case-insensitive. A file with any hard link besides the one
it is uploaded by is refused, both when the plan is made and on the open
descriptor before any bytes are read (task 395).

No file I/O of an upload path runs on the event loop: resolving, stating,
re-spelling and reading all run on one dedicated single-worker executor
under a named timeout, because a macOS privacy (TCC) dialog can block the
syscall until the owner answers. One worker means at most one thread can
be stuck that way. A call that times out leaves its worker in the syscall
until it returns (task 383): that stuck call is remembered and counted in
the log, later uploads are refused naming it instead of queueing behind
it for another generic timeout, and the refusal ends by itself when the
stuck call returns. No thread is killed and no other path reads the file.
"""

import asyncio
import fcntl
import logging
import mimetypes
import os
import stat
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future as ConcurrentFuture
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import cast

from playwright.async_api import FilePayload

from maxd.agent.tools.upload_plan import (
    NamedFile,
    UploadPlan,
    UploadRoots,
    name_files,
    sort_upload,
)
from maxd.browser.driver.files_logic import format_size

_LOG = logging.getLogger(__name__)

#: The most bytes one upload call sends in total, across all its files.
#: Playwright refuses file buffers totalling 50 MiB, so Max caps the total
#: below that and refuses naming the limit instead of failing in the driver.
MAX_UPLOAD_TOTAL_BYTES = 48 * 1024 * 1024
#: How long resolving and judging the named files may take before Max refuses.
UPLOAD_CHECK_TIMEOUT_SECONDS = 5.0
#: How long reading the approved files may take before Max refuses.
UPLOAD_READ_TIMEOUT_SECONDS = 30.0

#: What the model is told when a check or read does not finish in time. The
#: usual cause is a macOS privacy dialog waiting on the owner, so the
#: message says that instead of naming a path.
TIMED_OUT = (
    "Max could not read the file in time. macOS may be waiting for the owner "
    "to allow access on the Mac; ask them to check there, then call "
    "browser_upload again."
)

#: What the model is told when an earlier upload call is still stuck in its
#: syscall after timing out, so this call was not even started (task 383).
STUCK = (
    "Max cannot upload yet: an earlier upload file check or read is still "
    "stuck, most likely waiting for the owner to allow access on the Mac. "
    "Uploads work again once that earlier call returns; ask the owner to "
    "check the Mac, then call browser_upload again."
)

#: The one thread every upload file check and read runs on (see module doc).
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="max-upload-file")

#: Upload calls that timed out while their worker is still in its syscall,
#: by the future that finishes when the worker finally returns (task 383).
#: Module level, like the executor: a new adapter must not queue behind a
#: stuck call it does not know about. Counts only, never paths, in the log.
_STUCK: set[ConcurrentFuture[object]] = set()
_STUCK_LOCK = threading.Lock()


def stuck_upload_calls() -> int:
    """How many timed-out upload calls still hold the one worker."""
    with _STUCK_LOCK:
        _forget_stuck({call for call in _STUCK if call.done()})
        return len(_STUCK)


def _forget_stuck(calls: set[ConcurrentFuture[object]]) -> None:
    """Drop returned ``calls``; log the clear once, when the last one leaves.

    Call with ``_STUCK_LOCK`` held. A call is ``done()`` before its done
    callback runs, so either this poll or the callback can remove the last
    stuck call; whichever does logs, inside the lock, so a reader that sees
    zero stuck calls also sees the log line.
    """
    removed = calls & _STUCK
    _STUCK.difference_update(removed)
    if removed and not _STUCK:
        _LOG.info("upload_file_stuck_cleared", extra={"stuck_count": 0})


def _remember_stuck[T](call: ConcurrentFuture[T]) -> int:
    """Count ``call`` as stuck until it returns; the count after adding it."""
    if call.done():
        return stuck_upload_calls()
    with _STUCK_LOCK:
        _STUCK.add(cast(ConcurrentFuture[object], call))
        count = len(_STUCK)
    call.add_done_callback(_stuck_returned)
    return count


def _stuck_returned[T](call: ConcurrentFuture[T]) -> None:
    with _STUCK_LOCK:
        _forget_stuck({cast(ConcurrentFuture[object], call)})


type _ReadWork = Callable[[Sequence[NamedFile], int], list[FilePayload] | str]


def on_disk_path(path: Path) -> Path:
    """``path`` as the disk spells it, so a differently-cased name still matches the roots.

    macOS spells names case-insensitively: ``resolve`` keeps the case the
    model wrote, so the on-disk spelling comes from ``fcntl`` F_GETPATH
    behind this adapter. Linux filesystems spell names case-sensitively,
    so ``resolve`` already is the on-disk spelling there; the folded
    comparison in ``upload_plan`` is the second layer for odd mounts.

    The path is stated first and only a regular file or a folder is
    opened, non-blocking and without following links: opening a FIFO or a
    device for reading would block until a writer appears. Anything else
    raises ``OSError`` for the caller to refuse. A path that does not
    exist comes back as given, so a root folder that was never created
    (the run's downloads) still compares by its resolved spelling.
    """
    try:
        info = path.stat()
    except FileNotFoundError:
        return path
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise OSError(f"not a regular file or folder: {path.name}")
    if sys.platform != "darwin":
        return path
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        opened = os.fstat(fd)
        if not (stat.S_ISREG(opened.st_mode) or stat.S_ISDIR(opened.st_mode)):
            raise OSError(f"not a regular file or folder: {path.name}")
        raw = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0]
        return Path(os.fsdecode(raw))
    finally:
        os.close(fd)


def _mime_type(path: Path) -> str:
    """The type the browser gets for ``path``; unknown extensions are plain bytes."""
    return mimetypes.guess_type(path, strict=False)[0] or "application/octet-stream"


def _over_total(cap: int) -> str:
    return f"Those files together are larger than {format_size(cap)}; Max cannot upload them."


def _link_refusal(path: Path) -> str:
    return (
        f"Max uploads only files with exactly one hard link: {path}. "
        "If Max's other upload rules allow this file, ask the owner to make a separate "
        "copy of the file, then upload the copy."
    )


def read_upload(file: NamedFile, allowance: int, cap: int) -> bytes | str:
    """The file's bytes, read once from its own inode; or why it cannot go.

    The resolved path is stated first and must be a regular file, so a
    FIFO or device swapped in after the checks is refused instead of
    blocking the open. The open pins the inode, and the open file's
    device and inode must be the ones the plan checked, so a same-size
    file swapped in after the re-plan is refused instead of sent (task
    327 round 4); the size is checked on the open file, and the read
    never takes more than ``allowance`` bytes of the call's ``cap``
    total. The open file must still have exactly one hard link (task 395).
    A file rewritten in place (same inode, same size) after the
    plan is sent with its new bytes, by design: the plan checks the
    file's identity and size, not a hash of its contents.
    """
    path = file.real
    try:
        info = path.stat()
    except OSError:
        return f"Max cannot read the file at {path}."
    if not stat.S_ISREG(info.st_mode):
        return f"There is no file at {path}."
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return f"Max cannot read the file at {path}."
    try:
        opened = os.fstat(fd)
    except OSError:
        os.close(fd)
        return f"Max cannot read the file at {path}."
    if not stat.S_ISREG(opened.st_mode):
        os.close(fd)
        return f"There is no file at {path}."
    if (opened.st_dev, opened.st_ino) != (file.device, file.inode):
        os.close(fd)
        return f"The file at {path} changed while Max was checking it; call browser_upload again."
    if opened.st_nlink != 1:
        os.close(fd)
        return _link_refusal(file.named)
    if opened.st_size > allowance:
        os.close(fd)
        return _over_total(cap)
    with os.fdopen(fd, "rb") as handle:
        try:
            data = handle.read(allowance + 1)
        except OSError:
            return f"Max cannot read the file at {path}."
        if len(data) > allowance:
            return _over_total(cap)
        return data


def read_payloads(files: Sequence[NamedFile], cap: int) -> list[FilePayload] | str:
    """Every file's bytes, read once each after all the checks, or why one cannot go.

    The planned sizes are summed before any read and the running total is
    kept while reading, so the call never sends more than ``cap`` bytes
    in total, however the files grow between the checks and the read.
    """
    if sum(file.size for file in files) > cap:
        return _over_total(cap)
    payloads: list[FilePayload] = []
    sent = 0
    for file in files:
        data = read_upload(file, cap - sent, cap)
        if isinstance(data, str):
            return data
        sent += len(data)
        payloads.append(
            FilePayload(name=file.real.name, mimeType=_mime_type(file.real), buffer=data)
        )
    return payloads


def _resolved(named: tuple[Path, ...]) -> list[NamedFile] | str:
    """Where each named file is on disk, as the disk spells it; each must be a regular file.

    The resolved path is stated before anything opens it, so a FIFO or a
    device is refused at once instead of blocking an open.
    """
    files: list[NamedFile] = []
    for path in named:
        try:
            real = path.resolve(strict=True)
            info = real.stat()
        except (FileNotFoundError, NotADirectoryError):
            return f"There is no file at {path}."
        except (OSError, RuntimeError):
            # No permission, or a link loop: nothing Max can give the page.
            return f"Max cannot read the file at {path}."
        if not stat.S_ISREG(info.st_mode):
            return f"There is no file at {path}."
        if info.st_nlink != 1:
            return _link_refusal(path)
        try:
            spelled = on_disk_path(real)
        except OSError:
            return f"Max cannot read the file at {path}."
        files.append(NamedFile(path, spelled, info.st_size, info.st_dev, info.st_ino))
    return files


class UploadFiles:
    """The upload tool's file adapter: plan and read, off the event loop.

    ``read_work`` is the blocking read itself (``read_payloads`` in
    production); it is injected so a test can hold it and watch the loop
    keep serving while the call times out.
    """

    def __init__(
        self,
        home: Path,
        data_dir: Path,
        cap: int,
        check_timeout_s: float,
        read_timeout_s: float,
        read_work: _ReadWork,
    ) -> None:
        self._home = home
        self._data_dir = data_dir
        self._cap = cap
        self._check_timeout_s = check_timeout_s
        self._read_timeout_s = read_timeout_s
        self._read_work = read_work

    @classmethod
    def on_this_mac(cls, home: Path, data_dir: Path) -> "UploadFiles":
        return cls(
            home,
            data_dir,
            MAX_UPLOAD_TOTAL_BYTES,
            UPLOAD_CHECK_TIMEOUT_SECONDS,
            UPLOAD_READ_TIMEOUT_SECONDS,
            read_payloads,
        )

    async def plan(self, entries: list[str], downloads: Path) -> UploadPlan | str:
        """Which files the call names and how each is judged, or why it cannot go."""
        return await self._off_loop(partial(self._plan, entries, downloads), self._check_timeout_s)

    async def payloads(self, plan: UploadPlan) -> list[FilePayload] | str:
        """The approved files' bytes as buffers, or why one cannot go."""
        files = (*plan.browsing_files, *plan.other_files)
        return await self._off_loop(
            partial(self._read_work, files, self._cap), self._read_timeout_s
        )

    def _plan(self, entries: list[str], downloads: Path) -> UploadPlan | str:
        named = name_files(entries, downloads, self._home)
        if isinstance(named, str):
            return named
        files = _resolved(named)
        if isinstance(files, str):
            return files
        try:
            roots = UploadRoots(
                run_downloads=on_disk_path(downloads.resolve()),
                data_dir=on_disk_path(self._data_dir.resolve()),
            )
        except (OSError, RuntimeError):
            # A root Max cannot even state cannot be judged against.
            return "Max cannot check that file against its own folders, so it will not upload it."
        plan = sort_upload(files, roots)
        if isinstance(plan, str):
            return plan
        # The total is judged before the gate, so the owner is never asked
        # for an upload Max cannot send; the read enforces it again.
        if sum(file.size for file in (*plan.browsing_files, *plan.other_files)) > self._cap:
            return _over_total(self._cap)
        return plan

    async def _off_loop[T](self, work: Callable[[], T], timeout_s: float) -> T | str:
        stuck = stuck_upload_calls()
        if stuck:
            # Refuse at once, naming the stuck earlier call, instead of
            # queueing behind it for another generic timeout (task 383).
            _LOG.warning("upload_file_stuck_refused", extra={"stuck_count": stuck})
            return STUCK
        # The concurrent future, not the loop's wrapper: it is done when
        # the worker returns even if this loop has since closed, which is
        # what clears the stuck state (task 383).
        call = _EXECUTOR.submit(work)
        try:
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(call)), timeout_s)
        except TimeoutError as error:
            # The worker stays in its syscall; remember it so later calls
            # are refused by name until it returns. The error type and the
            # stuck count only: never a path, a name or file contents.
            count = _remember_stuck(call)
            _LOG.warning(
                "upload_file_check_timed_out",
                extra={"error": type(error).__name__, "stuck_count": count},
            )
            return TIMED_OUT
        except asyncio.CancelledError:
            # A cancelled caller leaves the same stuck worker behind.
            _remember_stuck(call)
            raise
