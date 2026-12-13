"""Open files along a resolved path with no link followed on the way.

Ported from Dot (``core/held.py`` and ``tools/files.py``'s ``replace_in``,
commit f220a1e). Every folder is opened in the one above with
``O_NOFOLLOW`` through ``dir_fd``, so a link put in a folder's or a file's
place after the path was classified and approved is refused (``ELOOP``, or
``ENOTDIR`` for a link in a folder's place) instead of followed. A file
opened to read must be a regular file: a named pipe would hold the reading
thread until a writer came. Every function here blocks.
"""

import contextlib
import errno
import os
import secrets
import stat
from collections.abc import Callable
from pathlib import Path

from maxd.files.guard import CallGuard

_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_LISTED = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NEW_FILE_MODE = 0o666
_NEW_FOLDER_MODE = 0o777


class NotRegularFile(OSError):
    """The name is a link, a pipe, a device or a folder, not a regular file."""


class SharedFile(OSError):
    """The file has more than one name, so its other names cannot be classified."""


def _step_flags() -> int:
    return getattr(os, "O_SEARCH", 0) | os.O_DIRECTORY | os.O_NOFOLLOW


def _step(folder: int, part: str, make: bool) -> int:
    try:
        return os.open(part, _step_flags(), dir_fd=folder)
    except FileNotFoundError:
        if not make:
            raise
    with contextlib.suppress(FileExistsError):
        os.mkdir(part, _NEW_FOLDER_MODE, dir_fd=folder)
    return os.open(part, _step_flags(), dir_fd=folder)


def _held(path: Path, make: bool) -> int:
    folder = os.open("/", getattr(os, "O_SEARCH", 0) | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            inner = _step(folder, part, make)
            os.close(folder)
            folder = inner
    except BaseException:
        os.close(folder)
        raise
    return folder


def held_folder(path: Path) -> int:
    """A descriptor of the folder at the resolved absolute ``path``, no link followed."""
    return _held(path, False)


def made_folder(path: Path) -> int:
    """:func:`held_folder`, making the folders that are not there on the way."""
    return _held(path, True)


def name_status(folder: int, name: str) -> os.stat_result | None:
    """What ``name`` in ``folder`` is, the name itself and not where a link leads."""
    try:
        return os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None


def open_regular(folder: int, name: str) -> int:
    """A read descriptor of the regular file ``name`` with exactly one name.

    A link, a pipe, a device or a folder raises :class:`NotRegularFile`; a
    file with a second name (a hard link, which may sit in a refused root)
    raises :class:`SharedFile`.
    """
    try:
        descriptor = os.open(name, _READ, dir_fd=folder)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.EISDIR):
            raise NotRegularFile(error.errno, "not a regular file", name) from error
        raise
    status = os.fstat(descriptor)
    if not stat.S_ISREG(status.st_mode):
        os.close(descriptor)
        raise NotRegularFile(errno.EINVAL, "not a regular file", name)
    if status.st_nlink > 1:
        os.close(descriptor)
        raise SharedFile(errno.EMLINK, "the file has more than one name", name)
    return descriptor


def read_regular(path: Path, limit: int) -> bytes:
    """Up to ``limit`` + 1 bytes of the regular file at the resolved ``path``."""
    folder = held_folder(path.parent)
    try:
        descriptor = open_regular(folder, path.name)
    finally:
        os.close(folder)
    with os.fdopen(descriptor, "rb") as handle:
        return handle.read(limit + 1)


def listed_folder(path: Path) -> int:
    """A descriptor of the folder at ``path`` to list, the folder itself not followed."""
    if path.parent == path:
        return os.open(path, _LISTED)
    above = held_folder(path.parent)
    try:
        return os.open(path.name, _LISTED, dir_fd=above)
    finally:
        os.close(above)


def replace_in(
    folder: int,
    name: str,
    data: bytes,
    guard: CallGuard,
    stamp: Callable[[os.stat_result], None],
) -> None:
    """Put ``data`` at ``name`` in ``folder`` through a temp file beside it, then ``os.replace``.

    What is at ``name`` is replaced, never followed: a hard link keeps the
    old bytes under its other name. A file that is there keeps its
    permission bits; a new one gets ``0o666`` less the umask. ``stamp``
    sees the new file (its device and inode) before it takes the name, and
    ``guard`` is committed right before the replace, so a timed-out call
    leaves the name as it was.
    """
    guard.check()
    held = name_status(folder, name)
    temp = f".{name}.{secrets.token_hex(8)}.tmp"
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _NEW_FILE_MODE, dir_fd=folder)
    try:
        with os.fdopen(handle, "wb") as stream:
            if held is not None and stat.S_ISREG(held.st_mode):
                os.fchmod(stream.fileno(), held.st_mode & 0o777)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stamp(os.fstat(stream.fileno()))
        guard.commit()
        os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp, dir_fd=folder)
        raise
