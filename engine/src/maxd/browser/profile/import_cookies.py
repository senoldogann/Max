"""Adapter that seeds the Max Chrome profile with the owner's cookies.

The cookie files are copied as files and never decrypted: Max's Chrome
is launched without Playwright's ``--use-mock-keychain`` and
``--password-store=basic`` default switches (see
``browser/driver/launch.py``), so Max's profile runs under the same real
macOS Keychain key (``Chrome Safe Storage``) as the owner's Chrome and
Chrome can read the copies as they are. Chrome must be
quit for the copy, which the ``SingletonLock`` symlink in the source user
data directory proves or disproves. Cookie contents are never logged; the
report carries file names and byte sizes only.
"""

import contextlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from maxd.browser.profile.layout import (
    COOKIES_JOURNAL_NAME,
    COOKIES_NAME,
    MaxProfileLayout,
    cookie_files_to_copy,
    layout_for_user_data_dir,
    minimal_local_state,
)

SINGLETON_LOCK_NAME = "SingletonLock"


class CookieImportError(Exception):
    """A cookie import failure with a stable machine-readable code."""

    code: ClassVar[str] = "cookie_import_error"


class ChromeRunningError(CookieImportError):
    """Chrome still holds the source profile, so cookies cannot be copied."""

    code: ClassVar[str] = "chrome_running"


class CookiesNotFoundError(CookieImportError):
    """The source profile has no ``Cookies`` file to import."""

    code: ClassVar[str] = "cookies_not_found"


@dataclass(frozen=True, slots=True)
class CopiedFile:
    """One copied cookie file and its size in bytes."""

    name: str
    byte_size: int


@dataclass(frozen=True, slots=True)
class ImportReport:
    """What a cookie import copied, and where it landed."""

    source_profile: str
    destination_profile_dir: Path
    copied: tuple[CopiedFile, ...]
    local_state_written: bool


def _lock_pid(source_user_data_dir: Path) -> int | None:
    """The pid a ``SingletonLock`` symlink points at, if it can be read.

    Chrome points the symlink at ``<hostname>-<pid>``. ``None`` means there
    is no lock; a lock whose pid cannot be parsed cannot prove Chrome quit,
    so it raises :class:`ChromeRunningError` instead.
    """
    lock = source_user_data_dir / SINGLETON_LOCK_NAME
    if not lock.is_symlink():
        if lock.exists():
            raise ChromeRunningError(
                "Chrome may be running: SingletonLock is not a symlink, "
                "so its owner cannot be checked; quit Chrome and retry"
            )
        return None
    target = os.readlink(lock)
    _, separator, tail = target.rpartition("-")
    pid_text = tail if separator else target
    if not pid_text.isdigit():
        raise ChromeRunningError(
            "Chrome may be running: SingletonLock does not name a pid, "
            "so its owner cannot be checked; quit Chrome and retry"
        )
    return int(pid_text)


def _pid_is_live(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OverflowError:
        return False
    return True


def refuse_while_chrome_runs(source_user_data_dir: Path) -> None:
    """Refuse while Chrome holds the profile; shared by every import (task 678)."""
    pid = _lock_pid(source_user_data_dir)
    if pid is not None and _pid_is_live(pid):
        raise ChromeRunningError(
            f"Chrome is running (pid {pid}) and holds the source profile; quit Chrome and retry"
        )


def ensure_max_profile(max_user_data_dir: Path) -> tuple[MaxProfileLayout, bool]:
    """Create the Max profile layout, writing a minimal ``Local State``.

    An existing ``Local State`` is left untouched. Returns the layout and
    whether the file was written.
    """
    layout = layout_for_user_data_dir(max_user_data_dir)
    layout.profile_dir.mkdir(parents=True, exist_ok=True)
    if layout.local_state_path.exists():
        return layout, False
    layout.local_state_path.write_text(minimal_local_state(), encoding="utf-8")
    return layout, True


def _copy_atomically(source: Path, destination: Path) -> int:
    """Copy one file via a temp file in the destination dir plus rename."""
    handle, temp_name = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp"
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as temp_file, source.open("rb") as source_file:
            shutil.copyfileobj(source_file, temp_file)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        temp_path.chmod(0o600)
        byte_size = temp_path.stat().st_size
        os.replace(temp_path, destination)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            temp_path.unlink()
        raise
    return byte_size


def import_cookies(
    source_user_data_dir: Path,
    source_profile: str,
    max_user_data_dir: Path,
) -> ImportReport:
    """Copy ``source_profile``'s cookies into the Max profile.

    ``source_profile`` is a profile directory name such as ``Default``.
    Refuses with :class:`ChromeRunningError` while Chrome holds the source
    profile and with :class:`CookiesNotFoundError` when there is no
    ``Cookies`` file. A re-import replaces the previous cookies, including
    dropping a stale ``Cookies-journal`` the source no longer has.
    """
    refuse_while_chrome_runs(source_user_data_dir)
    source_profile_dir = source_user_data_dir / source_profile
    available: set[str] = (
        {entry.name for entry in source_profile_dir.iterdir()}
        if source_profile_dir.is_dir()
        else set()
    )
    names = cookie_files_to_copy(available)
    if COOKIES_NAME not in names:
        raise CookiesNotFoundError(f"no Cookies file in source profile {source_profile!r}")
    layout, local_state_written = ensure_max_profile(max_user_data_dir)
    copied = tuple(
        CopiedFile(
            name=name,
            byte_size=_copy_atomically(source_profile_dir / name, layout.profile_dir / name),
        )
        for name in names
    )
    if COOKIES_JOURNAL_NAME not in names:
        with contextlib.suppress(FileNotFoundError):
            (layout.profile_dir / COOKIES_JOURNAL_NAME).unlink()
    return ImportReport(
        source_profile=source_profile,
        destination_profile_dir=layout.profile_dir,
        copied=copied,
        local_state_written=local_state_written,
    )
