"""Pure: which files an upload names, and whether each is the run's own download.

A bare file name means a file in the run's downloads folder. Any other file
is named by an absolute path (``~/`` is the owner's home) and is a send the
owner approves, one file per call, so the approval card can show its whole
path. Paths are judged by their text here, before the filesystem is
touched: ``..`` is collapsed, so a name cannot climb out of the folder and
still count as the run's own.
"""

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

#: Longest path a send-upload may name: the approval card shows it whole.
MAX_OTHER_PATH_CHARS = 280


@dataclass(frozen=True, slots=True)
class UploadPlan:
    #: Files named inside the run's own downloads folder.
    run_files: tuple[Path, ...]
    #: Files from anywhere else: the owner approves them as a send.
    other_files: tuple[Path, ...]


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


def plan_upload(entries: Sequence[str], downloads: Path, home: Path) -> UploadPlan | str:
    """Sort the named files into the run's own and the rest, or say what is wrong."""
    run_files: list[Path] = []
    other_files: list[Path] = []
    for entry in entries:
        candidate = _candidate(entry, downloads, home)
        if isinstance(candidate, str):
            return candidate
        normal = Path(os.path.normpath(candidate))
        if normal != downloads and normal.is_relative_to(downloads):
            run_files.append(normal)
        else:
            other_files.append(normal)
    if other_files and len(entries) > 1:
        return (
            "A file from outside this run's downloads folder needs the owner's approval: "
            "upload it on its own, one file per call."
        )
    if any(len(str(path)) > MAX_OTHER_PATH_CHARS for path in other_files):
        return f"That path is longer than {MAX_OTHER_PATH_CHARS} characters; Max cannot ask for it."
    return UploadPlan(tuple(run_files), tuple(other_files))
