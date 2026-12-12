"""Pure: which files an upload names, which go without asking, and which Max refuses.

A bare file name means a file in the run's downloads folder. Any other file
is named by an absolute path (``~/`` is the owner's home). Names are first
judged by their text, ``..`` collapsed, so a name cannot climb out of a
folder and still count as inside it. The adapter then resolves each name on
disk and hands both back here (task 327):

- only a file in the run's downloads folder goes as web browsing;
- any other file is a send the owner approves, one file per call, so the
  approval card can show its whole path and size;
- a hidden file, a file in a hidden folder, and anything in Max's data
  folder other than the run's own downloads are refused;
- a symlink is judged by its target, never by where it is named from.

Containment and hidden checks compare paths folded for case and Unicode
normalisation: the owner's disk is case-insensitive and stores names
decomposed, so a name spelled in another case or composed is still the
same file (task 327). The adapter also resolves each name to the path as the
disk spells it; the folded comparison is the second layer, so a path the
adapter could not re-spell is still judged right.
"""

import os
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

#: Longest path a send-upload may name: the approval card shows it whole.
MAX_OTHER_PATH_CHARS = 280


@dataclass(frozen=True, slots=True)
class UploadRoots:
    """The folders an upload is judged against, each already resolved on disk."""

    #: The run's own downloads folder.
    run_downloads: Path
    #: Max's data folder: never uploaded from, except the run's own downloads.
    data_dir: Path


@dataclass(frozen=True, slots=True)
class NamedFile:
    """One file as the model named it, where it resolves on disk, and its size then."""

    named: Path
    real: Path
    #: Bytes at resolve time; the card shows it, and the re-plan after the gate
    #: refuses a file whose size moved. The read after the gate enforces the cap.
    size: int
    #: The file's identity at resolve time: a same-size file swapped in
    #: before the read is a different inode and is refused (task 327 round 4).
    device: int
    inode: int


@dataclass(frozen=True, slots=True)
class UploadPlan:
    #: Files in the run's downloads: web browsing.
    browsing_files: tuple[NamedFile, ...]
    #: Files from anywhere else: the owner approves them as a send.
    other_files: tuple[NamedFile, ...]


def _candidate(entry: str, downloads: Path, home: Path) -> Path | str:
    if "\x00" in entry or not entry.strip():
        return "Name each file by its name in this run's downloads folder or by an absolute path."
    if "/" not in entry:
        return downloads / entry
    if entry.startswith("~/"):
        return home / entry[2:]
    if entry.startswith("/"):
        return Path(entry)
    return f"Use an absolute path, or a bare name from this run's downloads folder: {entry}"


def name_files(entries: Sequence[str], downloads: Path, home: Path) -> tuple[Path, ...] | str:
    """The absolute, normalized path of every named file, or what is wrong with a name."""
    named: list[Path] = []
    for entry in entries:
        candidate = _candidate(entry, downloads, home)
        if isinstance(candidate, str):
            return candidate
        named.append(Path(os.path.normpath(candidate)))
    return tuple(named)


def _folded(path: Path) -> Path:
    """``path`` for comparison only: the disk may spell its case or accents differently.

    macOS stores names decomposed (NFD) while other tools write them
    composed (NFC), and the disk is case-insensitive, so both spellings of
    one name must compare equal (task 327).
    """
    return Path(unicodedata.normalize("NFD", str(path)).casefold())


def _inside(path: Path, folder: Path) -> bool:
    return _folded(path) != _folded(folder) and _folded(path).is_relative_to(_folded(folder))


def _hidden(path: Path) -> bool:
    return any(part.startswith(".") for part in _folded(path).parts)


def upload_refusal(file: NamedFile, roots: UploadRoots) -> str | None:
    """Why Max refuses to upload ``file``, or ``None`` when it may go (asked or not)."""
    if _hidden(file.named) or _hidden(file.real):
        return f"Max does not upload hidden files or files in hidden folders: {file.named}"
    for path in (file.named, file.real):
        if _inside(path, roots.data_dir) and not _inside(path, roots.run_downloads):
            return f"Max does not upload files from its own data folder: {file.named}"
    return None


def sort_upload(files: Sequence[NamedFile], roots: UploadRoots) -> UploadPlan | str:
    """Sort resolved files into the ones that go as web browsing and the sends, or refuse."""
    browsing: list[NamedFile] = []
    other: list[NamedFile] = []
    for file in files:
        if refused := upload_refusal(file, roots):
            return refused
        if _inside(file.real, roots.run_downloads):
            browsing.append(file)
        else:
            other.append(file)
    if other and len(files) > 1:
        return (
            "A file from outside this run's downloads needs the owner's "
            "approval: upload it on its own, one file per call."
        )
    if any(len(str(file.real)) > MAX_OTHER_PATH_CHARS for file in other):
        return f"That path is longer than {MAX_OTHER_PATH_CHARS} characters; Max cannot ask for it."
    return UploadPlan(tuple(browsing), tuple(other))
