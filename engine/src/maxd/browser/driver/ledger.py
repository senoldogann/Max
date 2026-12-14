"""Which tabs each Max process has open (task 559, ported from Dot's
``browser/ledger.py`` at ``c72dfdb3e``, see ``docs/browser-parity.md``).

A tab ledger on disk: each process records the target ids of the tabs it
has open in Max's Chrome. On start, the next process closes the tabs a
process that did not end cleanly (a crash, a kill) left behind, and no
other tabs: a tab is known by the id Chrome gave it, which a Chrome that
restarted gives to no tab again, and by the process that opened it, whose
tabs are left alone while it lives.

The ledger is a small JSON file beside the Chrome profile, changed under an
exclusive ``flock`` of a file next to it. None of its files is opened
through a link: a link planted where one of them goes would make maxd,
which runs outside any sandbox, write or read what the link names.
Everything here blocks; the session calls it off the event loop.
"""

import contextlib
import fcntl
import json
import logging
import os
import stat
from collections.abc import Generator
from pathlib import Path
from typing import cast

_LOG = logging.getLogger(__name__)

LEDGER_FILE_NAME = "browser-tabs.json"
_MODE = 0o600
_NO_LINK = os.O_NOFOLLOW | os.O_CLOEXEC
_MOST_BYTES = 1 << 20


def ledger_path(data_dir: Path) -> Path:
    """Where the ledger lives: beside the Chrome profile, in the data folder."""
    return data_dir / LEDGER_FILE_NAME


@contextlib.contextmanager
def _held(path: Path) -> Generator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | _NO_LINK, _MODE)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def _text_of(path: Path) -> str:
    """The text of the regular file ``path``, never read through a link."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | _NO_LINK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError(f"{path.name} is not a regular file")
        return os.read(descriptor, _MOST_BYTES).decode("utf-8")
    finally:
        os.close(descriptor)


def _read(path: Path) -> dict[str, list[str]]:
    try:
        loaded: object = json.loads(_text_of(path))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        # A ledger that cannot be read names no tab: nothing is closed by
        # it, and it is written anew. Logged, never silently swallowed.
        _LOG.warning("browser_ledger_unreadable", extra={"error": str(error)})
        return {}
    if not isinstance(loaded, dict):
        return {}
    entries: dict[str, list[str]] = {}
    for pid, targets in cast(dict[str, object], loaded).items():
        if isinstance(targets, list):
            entries[pid] = [
                target for target in cast(list[object], targets) if isinstance(target, str)
            ]
    return entries


def _write(path: Path, entries: dict[str, list[str]]) -> None:
    kept = {pid: targets for pid, targets in entries.items() if targets}
    staged = path.with_suffix(".tmp")
    # What is left there (a staging that broke off, or a link) goes, not
    # what it names; the file is made anew, and the rename puts it where
    # the ledger was, link or not.
    staged.unlink(missing_ok=True)
    descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_LINK, _MODE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        out.write(json.dumps(kept))
    staged.replace(path)


def _alive(pid: str) -> bool:
    if not pid.isdigit():
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def record(path: Path, targets: frozenset[str]) -> None:
    """Note that this process has the tabs ``targets`` open now, and no other.

    Recording no tabs is how a clean shutdown leaves the ledger: its entry
    goes, so the next process closes nothing for it.
    """
    with _held(path):
        entries = _read(path)
        entries[str(os.getpid())] = sorted(targets)
        _write(path, entries)


def take_left(path: Path) -> frozenset[str]:
    """The tabs processes that no longer run left open, taken out of the ledger.

    The caller closes them. This process's own entry and a live process's
    tabs are never taken.
    """
    with _held(path):
        entries = _read(path)
        dead = [pid for pid in entries if pid != str(os.getpid()) and not _alive(pid)]
        if not dead:
            return frozenset()
        left = frozenset(target for pid in dead for target in entries.pop(pid))
        _write(path, entries)
        return left
