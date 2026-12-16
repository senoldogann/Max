"""The blocking file changes, on a path already resolved, classified and approved.

``write_file``, ``edit_file`` and ``undo_file`` open the folders along the
path with no link followed (:mod:`maxd.files.held`), keep the bytes a file
held in the undo journal first (when that fails the file is not changed),
and replace the file through a temp file beside it. Each takes the call's
guard (:mod:`maxd.files.guard`), its taint marks (:mod:`maxd.files.marks`)
and, outside the workspace, the :class:`Expected` bytes the owner's card was
built from: a file that changed since is not written. The ``preview_*``
functions build that card before the gate. Run all of them off the event
loop (:mod:`maxd.files.access`).
"""

import errno
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from maxd.files.guard import CallGuard
from maxd.files.held import SharedFile, held_folder, made_folder, name_status, open_regular
from maxd.files.held import replace_in as replace_held
from maxd.files.journal import JournalEntry, UndoJournal, digest
from maxd.files.marks import CallMarks, identity_of
from maxd.files.review import FileReview, change_review, new_file_review
from maxd.files.text import MAX_WRITE_BYTES, apply_edit

_MIB = 1024 * 1024


class FileToolError(Exception):
    """A file call that could not be done; the message is for the model."""


@dataclass(frozen=True, slots=True)
class Expected:
    """The file as the owner's card showed it: its SHA-256, or None for no file."""

    sha256: str | None


@dataclass(frozen=True, slots=True)
class Preview:
    """The card's review and the bytes it was built from."""

    review: FileReview
    expected: Expected


@dataclass(frozen=True, slots=True)
class _Held:
    data: bytes
    status: os.stat_result


def _held_bytes(folder: int, name: str, path: Path) -> _Held:
    descriptor = open_regular(folder, name)
    with os.fdopen(descriptor, "rb") as handle:
        status = os.fstat(handle.fileno())
        data = handle.read(MAX_WRITE_BYTES + 1)
    if len(data) > MAX_WRITE_BYTES:
        raise FileToolError(
            f"{path} is over {MAX_WRITE_BYTES // _MIB} MiB, too large to change with undo kept."
        )
    return _Held(data, status)


def _current(folder: int, name: str, path: Path) -> _Held | None:
    """What is at ``name`` now: None for nothing; a folder or a link is refused."""
    status = name_status(folder, name)
    if status is None:
        return None
    if stat.S_ISDIR(status.st_mode):
        raise FileToolError(f"{path} is a folder.")
    if not stat.S_ISREG(status.st_mode):
        raise FileToolError(f"{path} is a link or not a file; it is not written over.")
    return _held_bytes(folder, name, path)


def _matches(held: _Held | None, expected: Expected | None, path: Path) -> None:
    if expected is None:
        return
    found = None if held is None else digest(held.data)
    if found != expected.sha256:
        raise FileToolError(
            f"{path} changed after the owner was asked, so nothing was written. Read it "
            "again with file_read and ask again."
        )


def _fits(data: bytes) -> None:
    if len(data) > MAX_WRITE_BYTES:
        raise FileToolError(
            f"That is {len(data)} bytes; a write is at most {MAX_WRITE_BYTES // _MIB} MiB."
        )


def _decoded(held: _Held, path: Path) -> str:
    try:
        return held.data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise FileToolError(
            f"{path} is not UTF-8 text, the only kind file_edit changes."
        ) from error


def _was_marked(held: _Held | None, marks: CallMarks) -> bool:
    return held is not None and marks.marked((identity_of(held.status),))


def write_file(
    path: Path,
    data: bytes,
    journal: UndoJournal,
    guard: CallGuard,
    marks: CallMarks,
    expected: Expected | None,
) -> bool:
    """Put ``data`` at ``path``; True when the file was new. An overwrite is journaled first.

    A whole-file write carries no mark forward: written by an untainted
    conversation, the file is clear again.
    """
    _fits(data)
    folder = made_folder(path.parent)
    try:
        held = _current(folder, path.name, path)
        _matches(held, expected, path)
        if held is not None:
            guard.check()
            journal.record(path, held.data, data, _was_marked(held, marks))
        replace_held(folder, path.name, data, guard, lambda status: marks.stamp(status, False))
    finally:
        os.close(folder)
    return held is None


def _edited(held: _Held, old: str, new: str, replace_all: bool, path: Path) -> tuple[bytes, int]:
    edited = apply_edit(_decoded(held, path), old, new, replace_all)
    data = edited.text.encode("utf-8")
    _fits(data)
    return data, edited.replaced


def edit_file(
    path: Path,
    change: tuple[str, str, bool],
    journal: UndoJournal,
    guard: CallGuard,
    marks: CallMarks,
    expected: Expected | None,
) -> int:
    """Replace ``old`` with ``new`` (``change``) in the UTF-8 file at ``path``; the count."""
    old, new, replace_all = change
    folder = held_folder(path.parent)
    try:
        held = _held_bytes(folder, path.name, path)
        marked = _was_marked(held, marks)
        _matches(held, expected, path)
        data, replaced = _edited(held, old, new, replace_all, path)
        guard.check()
        journal.record(path, held.data, data, marked)
        replace_held(folder, path.name, data, guard, lambda status: marks.stamp(status, marked))
    finally:
        os.close(folder)
    return replaced


def _undo_entry(journal: UndoJournal, path: Path) -> JournalEntry:
    entry = journal.newest(path)
    if entry is None:
        raise FileToolError(f"No change to {path} in the last 24 hours is kept to undo.")
    return entry


def _unchanged_since(held: _Held | None, entry: JournalEntry, path: Path) -> _Held:
    """The file, when it still holds what Max wrote; else refuse: an undo would lose that."""
    if held is not None and digest(held.data) == entry.after_sha256:
        return held
    raise FileToolError(
        f"{path} has changed since Max's last change to it (by the owner or another app), "
        "so file_undo would lose that. Nothing was changed. To go back, read the file with "
        "file_read, then write what it should hold with file_write."
    )


def _undo_target(folder: int, path: Path) -> _Held | None:
    status = name_status(folder, path.name)
    if status is not None and not stat.S_ISREG(status.st_mode):
        raise FileToolError(f"{path} is now a folder or a link; it is not written over.")
    if status is not None and status.st_nlink > 1:
        raise SharedFile(errno.EMLINK, "the file has more than one name", path.name)
    return None if status is None else _held_bytes(folder, path.name, path)


def undo_file(
    path: Path,
    journal: UndoJournal,
    guard: CallGuard,
    marks: CallMarks,
    expected: Expected | None,
) -> int:
    """Put back the newest kept copy of ``path``; the bytes restored."""
    entry = _undo_entry(journal, path)
    data = journal.content(entry)
    folder = held_folder(path.parent)
    try:
        held = _unchanged_since(_undo_target(folder, path), entry, path)
        _matches(held, expected, path)
        carried = entry.before_marked or _was_marked(held, marks)
        replace_held(folder, path.name, data, guard, lambda status: marks.stamp(status, carried))
    finally:
        os.close(folder)
    journal.drop(entry)
    return len(data)


def _existing(path: Path) -> _Held | None:
    folder = held_folder(path.parent)
    try:
        return _current(folder, path.name, path)
    finally:
        os.close(folder)


def _expected(held: _Held | None) -> Expected:
    return Expected(None if held is None else digest(held.data))


def preview_write(path: Path, data: bytes) -> Preview:
    """The card for a whole-file write: the text of a new file, or a diff."""
    try:
        held = _existing(path)
    except FileNotFoundError:
        # A folder on the path does not exist yet: the write makes it.
        held = None
    if held is None:
        return Preview(new_file_review(data.decode("utf-8")), Expected(None))
    return Preview(change_review(str(path), held.data, data), _expected(held))


def preview_edit(path: Path, old: str, new: str, replace_all: bool) -> Preview:
    """The card for an edit: the diff it makes. A refused edit raises here, before any card."""
    folder = held_folder(path.parent)
    try:
        held = _held_bytes(folder, path.name, path)
    finally:
        os.close(folder)
    data, _ = _edited(held, old, new, replace_all, path)
    return Preview(change_review(str(path), held.data, data), _expected(held))


def preview_undo(path: Path, journal: UndoJournal) -> Preview:
    """The card for an undo: the diff from now to the kept copy. A refused undo raises here."""
    entry = _undo_entry(journal, path)
    data = journal.content(entry)
    folder = held_folder(path.parent)
    try:
        held = _undo_target(folder, path)
    finally:
        os.close(folder)
    held = _unchanged_since(held, entry, path)
    return Preview(change_review(str(path), held.data, data), _expected(held))


#: A whole-file bytes change: the file's bytes now (None for no file) to its
#: new bytes and a line naming what was done. It raises before anything is
#: written when the content or the file does not fit (task 865).
type Transform = Callable[[bytes | None], tuple[bytes, str]]


def _transform_target(held: _Held | None, create: bool, path: Path) -> None:
    if create and held is not None:
        raise FileToolError(
            f"{path} already exists; office_file create never replaces a file. "
            "Append or edit it, or move it to the Trash first."
        )
    if not create and held is None:
        raise FileToolError(f"{path} does not exist; create it first.")


def transform_file(
    path: Path,
    transform: Transform,
    create: bool,
    journal: UndoJournal,
    guard: CallGuard,
    marks: CallMarks,
    expected: Expected | None,
) -> str:
    """Replace ``path`` with ``transform`` of its bytes; the transform's line.

    Like :func:`edit_file`, an existing file is journaled first and its mark
    carries forward; ``create`` refuses an existing file and makes folders.
    """
    folder = made_folder(path.parent) if create else held_folder(path.parent)
    try:
        held = _current(folder, path.name, path)
        marked = _was_marked(held, marks)
        _matches(held, expected, path)
        _transform_target(held, create, path)
        data, done = transform(None if held is None else held.data)
        _fits(data)
        guard.check()
        if held is not None:
            journal.record(path, held.data, data, marked)
        replace_held(folder, path.name, data, guard, lambda status: marks.stamp(status, marked))
    finally:
        os.close(folder)
    return done


def preview_transform(
    path: Path,
    transform: Transform,
    create: bool,
    review_text: str,
    describe: Callable[[bytes], str],
) -> Preview:
    """The card for a bytes transform: what the file will hold, and the ask.

    The transform runs here, before any card, so a refused change raises
    instead of asking; the review is the requested content as text, never a
    binary diff (task 865).
    """
    try:
        held = _existing(path)
    except FileNotFoundError:
        if not create:
            raise
        held = None
    _transform_target(held, create, path)
    data, _ = transform(None if held is None else held.data)
    _fits(data)
    body = f"{describe(data)}\n{review_text}"
    return Preview(FileReview("text", body, tuple(body.splitlines()), ()), _expected(held))
