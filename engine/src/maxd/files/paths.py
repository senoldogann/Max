"""Where a path sits for the file tools: the workspace, outside it, or refused.

Ported from Dot (``policy/paths.py``, commit f220a1e): ``kernel_path``,
``expand_path``, ``within`` and ``classify_path``, reduced to the three
classes Max needs (docs/architecture/hands.md, "File tools"). A path is
resolved with ``realpath``, then named as the kernel names the place it
reaches (``F_GETPATH``), which joins the Data volume's firmlinks
(``/System/Volumes/Data/Users`` is ``/Users``) and a spelling in another
letter case; containment is then compared case-folded, since a Mac's volume
ignores case by default.

The classification is shared: the shell (task 321) can reuse it for the
same refused roots. The resolving functions read the disk (``realpath`` and
an open of the deepest folder), so callers run them in a worker thread.
"""

import errno
import fcntl
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from maxd.files.refused import ProtectedPaths, home_refused, names_app_bundle, protected_roots

#: ``workspace`` is free; ``outside`` reads taint and writes are
#: ``run_commands``; ``refused`` is never read or written.
type PathClass = Literal["workspace", "outside", "refused"]

#: The Max workspace, in the owner's home: outside the data dir (always
#: refused) and outside Desktop, Documents and Downloads, which need a
#: folder grant MaxAgent does not hold.
WORKSPACE_DIR_NAME = "Max"

SYSTEM_PREFIXES: tuple[str, ...] = (
    "/System",
    "/bin",
    "/sbin",
    "/usr/bin",
    "/usr/sbin",
    "/usr/lib",
    "/usr/libexec",
    "/etc",
    "/private/etc",
    "/Library",
    "/Applications",
    "/opt",
    "/var/db",
    "/private/var/db",
    "/cores",
    "/dev",
)
#: Names in ``~/.ssh`` that hold no private key. Every other name there is
#: refused, since a private key can be named anything.
SSH_PUBLIC_NAMES: frozenset[str] = frozenset({"known_hosts", "known_hosts.old", "config"})

# The other names macOS gives the root: the Data volume, ``/.nofollow`` and
# ``/.resolve/<flags>``; ``/.vol/<device>/<inode>`` names a file by number,
# which reaches every place, so it is refused.
_DATA_VOLUME: tuple[str, ...] = ("system", "volumes", "data")
_NO_FOLLOW = ".nofollow"
_RESOLVE = ".resolve"
_BY_NUMBER = ".vol"
#: MAXPATHLEN on macOS, the room F_GETPATH writes into.
_KERNEL_PATH_BYTES = 1024
_NOT_A_FOLDER: frozenset[int] = frozenset(
    {errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EACCES, errno.EPERM, errno.ENAMETOOLONG}
)


class PathRefused(ValueError):
    """The path names no place the file tools may use (a NUL, an unnamed folder)."""


@dataclass(frozen=True, slots=True)
class FileRoots:
    """The resolved roots one call is classified against."""

    home: Path
    workspace: Path
    ssh: Path
    refused: tuple[Path, ...]


def _folder_flags() -> int:
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    if sys.platform == "darwin":
        flags |= os.O_EVTONLY
    return flags


def _folder_path(folder: str) -> Path | None:
    """The kernel's name for ``folder`` (``F_GETPATH``), or None when it is no folder."""
    try:
        descriptor = os.open(folder, _folder_flags())
    except OSError as error:
        if error.errno in _NOT_A_FOLDER:
            return None
        raise
    try:
        if sys.platform != "darwin":
            return Path(os.path.realpath(folder))
        named: bytes = fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(_KERNEL_PATH_BYTES))
    finally:
        os.close(descriptor)
    return Path(os.fsdecode(named.split(b"\0", 1)[0]))


def kernel_path(path: Path) -> Path:
    """``path`` (absolute, links resolved) as the kernel names the place it reaches.

    The deepest folder on it that can be opened is asked its path and the
    rest of ``path`` follows that, so a spelling through the Data volume or
    in another letter case names the place itself.
    """
    parts = path.parts
    for depth in range(len(parts), 0, -1):
        folder = str(Path(*parts[:depth]))
        if len(folder) >= _KERNEL_PATH_BYTES:
            continue
        named = _folder_path(folder)
        if named is not None:
            return named.joinpath(*parts[depth:])
    raise PathRefused("the kernel names no folder of the path")


def expand_path(raw: str, home: Path, cwd: Path) -> Path:
    """``raw`` resolved to the kernel's name: ``~`` is ``home``, a relative path is in ``cwd``.

    Only ``~`` and ``~/`` expand; ``~name`` (another user's home) is refused,
    as is a NUL.
    """
    if "\0" in raw:
        raise PathRefused("a path cannot hold a NUL character")
    if raw == "~" or raw.startswith("~/"):
        candidate = home / raw[2:]
    elif raw.startswith("~"):
        raise PathRefused("only ~ and ~/ name the home folder")
    else:
        candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    return kernel_path(Path(os.path.realpath(candidate)))


def within(path: Path, prefix: Path) -> bool:
    """Whether ``path`` is ``prefix`` or inside it, letter case aside."""
    folded = str(path).casefold()
    root = str(prefix).casefold().rstrip("/")
    return folded == root or folded.startswith(f"{root}/") or root == ""


def _resolved(path: Path) -> Path:
    return kernel_path(Path(os.path.realpath(path)))


def _linked_from(folder: Path) -> tuple[Path, ...]:
    """Where the links directly in ``folder`` lead, resolved; none when it cannot be read."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return ()
    return tuple(_resolved(Path(entry.path)) for entry in entries if entry.is_symlink())


def file_roots(home: Path, data_dir: Path, workspace: Path, protected: ProtectedPaths) -> FileRoots:
    """The roots, resolved now, so a link swapped in since the last call is followed.

    The data dir counts by its realpath and by where each link in it leads
    (the development ``engine`` symlink to the checkout), and LaunchAgents
    by where its links lead too: launchd loads a linked job as well. The
    home list and the protected paths are :mod:`maxd.files.refused`.
    """
    data = _resolved(data_dir)
    refused = (
        data,
        *_linked_from(data),
        *_linked_from(_resolved(home / "Library" / "LaunchAgents")),
        *(_resolved(path) for path in home_refused(home)),
        *(_resolved(path) for path in protected_roots(protected)),
        *(_resolved(Path(prefix)) for prefix in SYSTEM_PREFIXES),
    )
    return FileRoots(_resolved(home), _resolved(workspace), _resolved(home / ".ssh"), refused)


def _without_root_names(parts: tuple[str, ...]) -> tuple[str, ...]:
    rest = parts[1:]
    while True:
        lead = tuple(name.casefold() for name in rest[: len(_DATA_VOLUME)])
        if lead[:1] == (_NO_FOLLOW,):
            rest = rest[1:]
        elif lead[:1] == (_RESOLVE,) and len(rest) > 1:
            rest = rest[2:]
        elif lead == _DATA_VOLUME:
            rest = rest[len(_DATA_VOLUME) :]
        else:
            return (*parts[:1], *rest)


def _by_number(path: Path) -> bool:
    return tuple(name.casefold() for name in _without_root_names(path.parts)[1:2]) == (_BY_NUMBER,)


def _private_ssh(path: Path, ssh: Path) -> bool:
    """Whether ``path`` is ``~/.ssh`` itself or a file in it other than a public one."""
    if not within(path, ssh):
        return False
    name = path.name.casefold()
    inner = len(path.parts) - len(ssh.parts)
    return inner != 1 or not (name.endswith(".pub") or name in SSH_PUBLIC_NAMES)


def holds_refused(path: Path, roots: FileRoots) -> bool:
    """Whether a refused root (or ``~/.ssh``) lies inside ``path``.

    Moving such a folder to the Trash would move the refused root with it.
    """
    return any(within(root, path) for root in (*roots.refused, roots.ssh))


def change_refused(path: Path, roots: FileRoots) -> bool:
    """Whether a write, an edit, an undo or a move to the Trash is refused at ``path``.

    Everything refused to read, and all of ``~/.ssh``: its ``config`` runs a
    command on the next ``ssh`` (``ProxyCommand``), and ``known_hosts``
    decides which host is trusted. Reading those two stays allowed.
    """
    return classify_path(path, roots) == "refused" or within(path, roots.ssh)


def classify_path(path: Path, roots: FileRoots) -> PathClass:
    """The class of an already resolved absolute path. Refused wins over the workspace."""
    if _by_number(path) or _private_ssh(path, roots.ssh) or names_app_bundle(path):
        return "refused"
    if any(within(path, root) for root in roots.refused):
        return "refused"
    if within(path, roots.workspace):
        return "workspace"
    return "outside"
