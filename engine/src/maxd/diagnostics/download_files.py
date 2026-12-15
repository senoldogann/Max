"""Private temporary storage for a diagnostic download, with descriptor-bound cleanup."""

import errno
import os
import re
import stat
from collections.abc import Generator
from contextlib import contextmanager, suppress
from io import FileIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

from maxd.private_data import DATA_DIR_MODE, PRIVATE_FILE_MODE

BUNDLE_DIRECTORY = ".diagnostic-downloads"
_LEFTOVER = re.compile(r"[0-9a-f]{32}\.(?:stage|zip)")
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def _directory(data_dir: Path, purpose: Literal["stage", "startup"]) -> Generator[int]:
    parent = os.open(data_dir, _DIRECTORY_FLAGS)
    try:
        if purpose == "stage":
            with suppress(FileExistsError):
                os.mkdir(BUNDLE_DIRECTORY, DATA_DIR_MODE, dir_fd=parent)
        directory = os.open(BUNDLE_DIRECTORY, _DIRECTORY_FLAGS, dir_fd=parent)
        try:
            status = os.fstat(directory)
            if status.st_uid != os.geteuid() or stat.S_IMODE(status.st_mode) != DATA_DIR_MODE:
                raise PermissionError("The diagnostic download directory must be private.")
            yield directory
        finally:
            os.close(directory)
    finally:
        os.close(parent)


def _write_all(file: FileIO, data: bytes) -> None:
    remaining = memoryview(data)
    while remaining:
        written = file.write(remaining)
        if written is None or written <= 0:
            raise OSError(errno.EIO, "The diagnostic archive write made no progress.")
        remaining = remaining[written:]


@contextmanager
def stage_download(data_dir: Path, data: bytes) -> Generator[FileIO]:
    """Publish a whole 0600 archive, pin its open file, and unlink it on exit."""
    with _directory(data_dir, "stage") as directory:
        archive_id = uuid4().hex
        initial, final = f"{archive_id}.stage", f"{archive_id}.zip"
        fd = os.open(
            initial,
            os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            PRIVATE_FILE_MODE,
            dir_fd=directory,
        )
        name = initial
        try:
            with FileIO(fd, "r+b") as output:
                os.fchmod(output.fileno(), PRIVATE_FILE_MODE)
                _write_all(output, data)
                output.seek(0)
                os.rename(initial, final, src_dir_fd=directory, dst_dir_fd=directory)
                name = final
                yield output
        finally:
            with suppress(FileNotFoundError):
                os.unlink(name, dir_fd=directory)


def remove_abandoned_bundles(data_dir: Path) -> int:
    """Sweep only known archive files after taking the data-dir startup lock."""
    removed = 0
    try:
        with _directory(data_dir, "startup") as directory:
            for name in os.listdir(directory):
                if not _LEFTOVER.fullmatch(name):
                    continue
                try:
                    state = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if stat.S_ISREG(state.st_mode) and state.st_nlink == 1:
                        os.unlink(name, dir_fd=directory)
                        removed += 1
                except FileNotFoundError:
                    continue
    except FileNotFoundError:
        pass  # No archive directory has been created yet.
    return removed
