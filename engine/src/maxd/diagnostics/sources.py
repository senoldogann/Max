"""Read snapshots of only the engine's dedicated, rotated diagnostic files."""

import os
import stat
from collections.abc import Generator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from io import FileIO
from pathlib import Path

from maxd.diagnostics.sink import BACKUP_COUNT, MAX_BYTES, SINK_FILE_NAME

_READ_BYTES = 64 * 1024
_MAX_LINE_BYTES = 64 * 1024
_NAMES = (
    *(f"{SINK_FILE_NAME}.{index}" for index in range(BACKUP_COUNT, 0, -1)),
    SINK_FILE_NAME,
)


class DiagnosticsSourceError(RuntimeError):
    """The source cannot be read safely or no longer matches the captured prefix."""


class SourceTooLarge(DiagnosticsSourceError):
    """A retained source file or one of its lines exceeded the bound."""


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A file pinned by descriptor and size, valid only inside the snapshot context."""

    _file: FileIO
    _size: int

    def lines(self) -> Iterator[bytes]:
        """Read the captured prefix. A crash-torn final record lacks a newline.

        The export parses complete, validated records only; it can count a
        torn record without trying to recover whether it held private data.
        """
        offset = 0
        pending = b""
        while offset < self._size:
            try:
                block = os.pread(self._file.fileno(), min(_READ_BYTES, self._size - offset), offset)
            except (OSError, ValueError) as error:
                raise DiagnosticsSourceError("Reading the diagnostic prefix failed.") from error
            if not block:
                raise DiagnosticsSourceError("A diagnostic file shrank during the snapshot.")
            offset += len(block)
            *complete, pending = (pending + block).split(b"\n")
            for line in complete:
                if len(line) >= _MAX_LINE_BYTES:
                    raise SourceTooLarge("A diagnostic line exceeded its size limit.")
                yield line + b"\n"
            if len(pending) >= _MAX_LINE_BYTES:
                raise SourceTooLarge("A diagnostic line exceeded its size limit.")
        if pending:
            yield pending


def _snapshot(directory: int, stack: ExitStack) -> tuple[SourceFile, ...]:
    files: list[SourceFile] = []
    identities: set[tuple[int, int]] = set()
    for name in _NAMES:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            continue
        file = stack.enter_context(FileIO(fd, "rb"))
        status = os.fstat(file.fileno())
        if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1:
            raise DiagnosticsSourceError("A diagnostic source is not a single-link regular file.")
        identity = (status.st_dev, status.st_ino)
        if identity in identities:
            raise DiagnosticsSourceError("Diagnostic files rotated while opening the snapshot.")
        if status.st_size > MAX_BYTES:
            raise SourceTooLarge("A diagnostic file exceeded its size limit.")
        identities.add(identity)
        files.append(SourceFile(file, status.st_size))
    return tuple(files)


@contextmanager
def open_sources(directory: Path) -> Generator[tuple[SourceFile, ...]]:
    """Pin fixed source names under a non-symlinked log directory, oldest first."""
    with ExitStack() as stack:
        try:
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            files = ()
        except OSError as error:
            raise DiagnosticsSourceError("Opening the diagnostic log directory failed.") from error
        else:
            stack.callback(os.close, fd)
            try:
                files = _snapshot(fd, stack)
            except OSError as error:
                raise DiagnosticsSourceError("Opening a diagnostic source failed.") from error
        yield files
