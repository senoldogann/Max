"""Private screenshot storage. Files are staged before, and published inside, the writer lock."""

import os
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast
from uuid import UUID

#: A staged screenshot this old was left by a crashed writer; live writers
#: hold theirs for at most one SQLite busy wait (seconds).
ABANDONED_STAGE_SECONDS = 600


class _URL(Protocol):
    def setResourceValue_forKey_error_(
        self, value: bool, key: str, error: None
    ) -> tuple[bool, object]: ...


class _URLFactory(Protocol):
    def fileURLWithPath_(self, path: str) -> _URL: ...


class _Foundation(Protocol):
    NSURL: _URLFactory
    NSURLIsExcludedFromBackupKey: str


def _private_directory(root: Path) -> None:
    if root.is_symlink():
        raise OSError("Report screenshot directory must not be a symlink")
    root.mkdir(mode=0o700, exist_ok=True)
    root.chmod(0o700)
    if sys.platform == "darwin":
        foundation = cast(_Foundation, import_module("Foundation"))
        url = foundation.NSURL.fileURLWithPath_(str(root))
        excluded, _ = url.setResourceValue_forKey_error_(
            True, foundation.NSURLIsExcludedFromBackupKey, None
        )
        if not excluded:
            raise OSError("Could not exclude report screenshots from backups")


@contextmanager
def stage_screenshot(root: Path, data: bytes | None) -> Generator[Path | None]:
    if data is None:
        yield None
        return
    _private_directory(root)
    handle, name = tempfile.mkstemp(prefix=".report-", suffix=".tmp", dir=root)
    path = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        yield path
    finally:
        path.unlink(missing_ok=True)


def publish_screenshot(temporary: Path | None, destination: Path) -> None:
    if temporary is not None:
        temporary.replace(destination)


def is_abandoned_stage(modified: float, now: float) -> bool:
    """A staged file older than ``ABANDONED_STAGE_SECONDS`` belongs to no live writer."""
    return now - modified > ABANDONED_STAGE_SECONDS


def remove_abandoned_screenshots(root: Path, known_ids: set[str], now: float) -> None:
    """Remove only paths used by this store, inside the store's writer transaction.

    Writers stage before they take the lock, so a fresh staged file may be
    another writer's (or this one's) and stays; only an old one is left
    over from a crash.
    """
    if not root.is_dir():
        return
    if root.is_symlink():
        raise OSError("Report screenshot directory must not be a symlink")
    for path in root.glob(".report-*.tmp"):
        try:
            modified = path.stat().st_mtime
        except FileNotFoundError:
            continue  # Its writer published or dropped it since the listing.
        if is_abandoned_stage(modified, now):
            path.unlink(missing_ok=True)
    for path in root.glob("*.jpg"):
        try:
            key = UUID(path.stem)
        except ValueError:
            continue
        if key.version == 4 and str(key) == path.stem and path.stem not in known_ids:
            path.unlink()
