"""The blocking reads, lists and moves to the Trash, on a path already resolved and checked.

Each one opens the folders along the path with no link followed
(:mod:`maxd.files.held`), so a link put on the path after the check is
refused rather than followed. A read and a list name the files they opened
(device and inode), for the per-file taint marks. Writes, edits and undos
are :mod:`maxd.files.changes`. Run them off the event loop
(:mod:`maxd.files.access`).
"""

import errno
import io
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import TextIO

from maxd.files.guard import CallGuard
from maxd.files.held import (
    NotRegularFile,
    SharedFile,
    held_folder,
    listed_folder,
    name_status,
    open_regular,
)
from maxd.files.marks import identity_of
from maxd.files.text import (
    MAX_LINE_CHARS,
    MAX_READ_LINES,
    Entry,
    EntryKind,
    cut_line,
    is_binary,
    listing,
    numbered,
)
from maxd.files.trash import Trasher
from maxd.store.file_taint import FileIdentity

_HEAD_BYTES = 8192
_SKIP_CHARS = 65_536


@dataclass(frozen=True, slots=True)
class Looked:
    """What a read or a list shows, and the files it showed."""

    text: str
    files: tuple[FileIdentity, ...]


def os_error_text(error: OSError, path: Path) -> str:
    """What the model reads for an ``OSError`` on ``path``: the path and the system's reason."""
    if isinstance(error, SharedFile):
        return (
            f"{path} has more than one name (a hard link). Max cannot tell where its "
            "other names are, so it is refused."
        )
    if isinstance(error, NotRegularFile):
        return f"{path} is a link, a pipe, a device or a folder, not a file."
    if isinstance(error, FileNotFoundError):
        return f"Nothing is at {path}."
    if error.errno in (errno.ELOOP, errno.ENOTDIR):
        return (
            f"A folder on {path} is a link or not a folder. Links are not followed; "
            "give the path where it leads."
        )
    reason = error.strerror or type(error).__name__
    return f"{path} could not be opened: {reason}."


def _lines(handle: TextIO) -> Iterator[str]:
    """The file's lines, each at most :data:`MAX_LINE_CHARS`; an overlong one is skipped through."""
    while chunk := handle.readline(MAX_LINE_CHARS + 1):
        if chunk.endswith("\n") or len(chunk) <= MAX_LINE_CHARS:
            yield cut_line(chunk)
            continue
        more = 1
        while rest := handle.readline(_SKIP_CHARS):
            more += len(rest.rstrip("\r\n"))
            if rest.endswith("\n"):
                break
        yield chunk[:MAX_LINE_CHARS] + f" […{more} more characters]"


def read_text(path: Path, offset: int) -> Looked:
    """Numbered lines of the text file at ``path`` from ``offset``; a binary file is named only."""
    folder = held_folder(path.parent)
    try:
        descriptor = open_regular(folder, path.name)
    finally:
        os.close(folder)
    with os.fdopen(descriptor, "rb") as raw:
        status = os.fstat(raw.fileno())
        shown = (identity_of(status),)
        if is_binary(raw.read(_HEAD_BYTES)):
            return Looked(
                f"{path} is a binary file ({status.st_size} bytes); file_read shows text only.",
                shown,
            )
        raw.seek(0)
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
        lines = _lines(text)
        window = list(islice(lines, offset - 1, offset - 1 + MAX_READ_LINES))
        more = next(lines, None) is not None
    return Looked(numbered(window, offset, more), shown)


def _kind(mode: int) -> EntryKind:
    if stat.S_ISDIR(mode):
        return "folder"
    if stat.S_ISREG(mode):
        return "file"
    if stat.S_ISLNK(mode):
        return "link"
    return "other"


def list_folder(path: Path) -> Looked:
    """The names in the folder at ``path``; links are named, never entered."""
    folder = listed_folder(path)
    try:
        found: list[Entry] = []
        files: list[FileIdentity] = []
        with os.scandir(folder) as listed:
            for entry in listed:
                status = entry.stat(follow_symlinks=False)
                found.append(Entry(entry.name, _kind(status.st_mode), status.st_size))
                if stat.S_ISREG(status.st_mode):
                    files.append(identity_of(status))
    finally:
        os.close(folder)
    return Looked(listing(found), tuple(files))


def trash_item(path: Path, trasher: Trasher, guard: CallGuard) -> Path:
    """Move the file or folder at ``path`` to the Trash; where it went.

    The name is checked through held folders first. The move itself goes
    through Finder's API under ``/.nofollow`` (:class:`maxd.files.trash.MacTrash`),
    so a link put on the path after this check is refused, not followed.
    """
    folder = held_folder(path.parent)
    try:
        status = name_status(folder, path.name)
    finally:
        os.close(folder)
    if status is None:
        raise FileNotFoundError(errno.ENOENT, "not found", str(path))
    if stat.S_ISREG(status.st_mode) and status.st_nlink > 1:
        raise SharedFile(errno.EMLINK, "the file has more than one name", path.name)
    guard.commit()
    return trasher.trash(path)
