"""Private modes for the data dir and the files that hold the owner's data.

The data dir holds the store, IDENTITY.md, SOUL.md and MEMORY.md. It is created 0700 and
those files are kept 0600; existing installs are tightened on start, so a
dir or file created by an older maxd with wider modes does not stay wide.
"""

import stat
import sys
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

DATA_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600

# The store plus its SQLite sidecars, and the owner's three memory files.
PRIVATE_FILE_NAMES = (
    "maxd.sqlite3",
    "maxd.sqlite3-journal",
    "maxd.sqlite3-wal",
    "maxd.sqlite3-shm",
    "IDENTITY.md",
    "SOUL.md",
    "MEMORY.md",
)


def ensure_private_data_dir(data_dir: Path) -> None:
    """Create ``data_dir`` 0700 when missing and tighten an existing one."""
    data_dir.mkdir(mode=DATA_DIR_MODE, parents=True, exist_ok=True)
    data_dir.chmod(DATA_DIR_MODE)


class _URL(Protocol):
    def setResourceValue_forKey_error_(
        self, value: bool, key: str, error: None
    ) -> tuple[bool, object]: ...


class _URLFactory(Protocol):
    def fileURLWithPath_(self, path: str) -> _URL: ...


class _Foundation(Protocol):
    NSURL: _URLFactory
    NSURLIsExcludedFromBackupKey: str


def private_directory(root: Path, purpose: str) -> None:
    """Create a 0700 directory under the data dir and keep it out of backups.

    The reports and attachments directories hold owner data, so they are
    private and stay on the Mac: Time Machine and iCloud never copy them.
    """
    if root.is_symlink():
        raise OSError(f"{purpose} directory must not be a symlink")
    root.mkdir(mode=DATA_DIR_MODE, exist_ok=True)
    root.chmod(DATA_DIR_MODE)
    if sys.platform == "darwin":
        foundation = cast(_Foundation, import_module("Foundation"))
        url = foundation.NSURL.fileURLWithPath_(str(root))
        excluded, _ = url.setResourceValue_forKey_error_(
            True, foundation.NSURLIsExcludedFromBackupKey, None
        )
        if not excluded:
            raise OSError(f"Could not exclude the {purpose} directory from backups")


def tighten_private_files(data_dir: Path) -> None:
    """Set every private file that exists in ``data_dir`` to 0600.

    Symlinks are left alone: chmod would follow one out of the data dir.
    """
    for name in PRIVATE_FILE_NAMES:
        path = data_dir / name
        if path.is_symlink():
            continue
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISREG(mode):
            path.chmod(PRIVATE_FILE_MODE)


# A run writes its system prompt to one of these in the data dir and
# deletes it when the run ends; a crash leaves it behind holding IDENTITY.md,
# SOUL.md and MEMORY.md.
SYSTEM_PROMPT_FILE_PREFIX = ".system-prompt-"
SYSTEM_PROMPT_FILE_SUFFIX = ".txt"


def remove_stale_system_prompt_files(data_dir: Path) -> int:
    """Delete leftover per-run system-prompt files; return how many went.

    Only one maxd runs per data dir, so at start none of them is owned by
    a live run. Symlinks are never followed: one is left alone, and only
    regular files are removed.
    """
    pattern = f"{SYSTEM_PROMPT_FILE_PREFIX}*{SYSTEM_PROMPT_FILE_SUFFIX}"
    removed = 0
    for path in data_dir.glob(pattern):
        if path.is_symlink():
            continue
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISREG(mode):
            path.unlink()
            removed += 1
    return removed
