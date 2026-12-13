"""The blocking file operations, on a path already resolved, classified and approved.

Each one opens the folders along the path with no link followed
(:mod:`maxd.files.held`), so a link put on the path after the check is
refused rather than followed. Writes go to a temp file beside the target,
then ``os.replace``; the bytes a file held before a write, an edit or an
undo's restore are kept in the undo journal first, and when that fails the
file is not changed. Run them off the event loop (:mod:`maxd.files.access`).
"""

import errno
import io
import os
import stat
from collections.abc import Iterator
from itertools import islice
from pathlib import Path
from typing import TextIO

from maxd.files.held import (
    NotRegularFile,
    SharedFile,
    held_folder,
    listed_folder,
    made_folder,
    name_status,
    open_regular,
    replace_in,
)
from maxd.files.journal import UndoJournal
from maxd.files.text import (
    MAX_LINE_CHARS,
    MAX_READ_LINES,
    MAX_WRITE_BYTES,
    Entry,
    EntryKind,
    apply_edit,
    cut_line,
    is_binary,
    listing,
    numbered,
)
from maxd.files.trash import Trasher

_HEAD_BYTES = 8192
_SKIP_CHARS = 65_536


class FileToolError(Exception):
    """A file call that could not be done; the message is for the model."""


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


def read_text(path: Path, offset: int) -> str:
    """Numbered lines of the text file at ``path`` from ``offset``; a binary file is named only."""
    folder = held_folder(path.parent)
    try:
        descriptor = open_regular(folder, path.name)
    finally:
        os.close(folder)
    with os.fdopen(descriptor, "rb") as raw:
        if is_binary(raw.read(_HEAD_BYTES)):
            size = os.fstat(raw.fileno()).st_size
            return f"{path} is a binary file ({size} bytes); file_read shows text only."
        raw.seek(0)
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
        lines = _lines(text)
        window = list(islice(lines, offset - 1, offset - 1 + MAX_READ_LINES))
        more = next(lines, None) is not None
    return numbered(window, offset, more)


def _kind(mode: int) -> EntryKind:
    if stat.S_ISDIR(mode):
        return "folder"
    if stat.S_ISREG(mode):
        return "file"
    if stat.S_ISLNK(mode):
        return "link"
    return "other"


def list_folder(path: Path) -> str:
    """The names in the folder at ``path``; links are named, never entered."""
    folder = listed_folder(path)
    try:
        found: list[Entry] = []
        with os.scandir(folder) as listed:
            for entry in listed:
                status = entry.stat(follow_symlinks=False)
                found.append(Entry(entry.name, _kind(status.st_mode), status.st_size))
    finally:
        os.close(folder)
    return listing(found)


def _held_bytes(folder: int, name: str, path: Path) -> bytes:
    descriptor = open_regular(folder, name)
    with os.fdopen(descriptor, "rb") as handle:
        data = handle.read(MAX_WRITE_BYTES + 1)
    if len(data) > MAX_WRITE_BYTES:
        raise FileToolError(
            f"{path} is over {MAX_WRITE_BYTES // (1024 * 1024)} MiB, too large to change "
            "with undo kept."
        )
    return data


def _previous(folder: int, name: str, path: Path) -> bytes | None:
    """What a write replaces: None for a new file; a folder or a link is refused."""
    status = name_status(folder, name)
    if status is None:
        return None
    if stat.S_ISDIR(status.st_mode):
        raise FileToolError(f"{path} is a folder.")
    if not stat.S_ISREG(status.st_mode):
        raise FileToolError(f"{path} is a link or not a file; it is not written over.")
    return _held_bytes(folder, name, path)


def _fits(data: bytes) -> None:
    if len(data) > MAX_WRITE_BYTES:
        raise FileToolError(
            f"That is {len(data)} bytes; a write is at most {MAX_WRITE_BYTES // (1024 * 1024)} MiB."
        )


def write_file(path: Path, data: bytes, journal: UndoJournal) -> bool:
    """Put ``data`` at ``path``; True when the file was new. An overwrite is journaled first."""
    _fits(data)
    folder = made_folder(path.parent)
    try:
        previous = _previous(folder, path.name, path)
        if previous is not None:
            journal.record(path, previous)
        replace_in(folder, path.name, data)
    finally:
        os.close(folder)
    return previous is None


def edit_file(path: Path, old: str, new: str, replace_all: bool, journal: UndoJournal) -> int:
    """Replace ``old`` with ``new`` in the UTF-8 file at ``path``; the count replaced."""
    folder = held_folder(path.parent)
    try:
        held = _held_bytes(folder, path.name, path)
        try:
            text = held.decode("utf-8")
        except UnicodeDecodeError as error:
            raise FileToolError(
                f"{path} is not UTF-8 text, the only kind file_edit changes."
            ) from error
        edited = apply_edit(text, old, new, replace_all)
        data = edited.text.encode("utf-8")
        _fits(data)
        journal.record(path, held)
        replace_in(folder, path.name, data)
    finally:
        os.close(folder)
    return edited.replaced


def undo_file(path: Path, journal: UndoJournal) -> int:
    """Put back the newest kept copy of ``path``; the bytes restored."""
    entry = journal.newest(path)
    if entry is None:
        raise FileToolError(f"No change to {path} in the last 24 hours is kept to undo.")
    data = journal.content(entry)
    folder = made_folder(path.parent)
    try:
        status = name_status(folder, path.name)
        if status is not None and not stat.S_ISREG(status.st_mode):
            raise FileToolError(f"{path} is now a folder or a link; it is not written over.")
        if status is not None and status.st_nlink > 1:
            raise SharedFile(errno.EMLINK, "the file has more than one name", path.name)
        replace_in(folder, path.name, data)
    finally:
        os.close(folder)
    journal.drop(entry)
    return len(data)


def trash_item(path: Path, trasher: Trasher) -> Path:
    """Move the file or folder at ``path`` to the Trash; where it went.

    The name is checked through held folders first. The move itself goes
    through Finder's API by path, which follows links: a link put in a
    folder's place between this check and the move is the one gap, and it
    can only move an item to the Trash, from where the owner puts it back.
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
    return trasher.trash(path)
