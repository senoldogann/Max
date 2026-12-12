"""Read the files an upload sends, once each, after all the checks (task 327).

The tool resolves and judges names in ``upload_plan`` and the gate decides;
only then does this module touch the files' bytes. Each file is read once,
from its own inode, with one named size cap, and handed to the browser as a
buffer, never as a path, so a swap of the path after the checks cannot
change what the page gets. The on-disk spelling of a path comes from the
disk itself on macOS, where names are case-insensitive.
"""

import array
import fcntl
import mimetypes
import os
import stat
import sys
from pathlib import Path

from playwright.async_api import FilePayload

from maxd.browser.driver.files_logic import format_size

#: The most bytes an upload reads into memory at once, in one read after the gate.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def on_disk_path(path: Path) -> Path:
    """``path`` as the disk spells it, so a differently-cased name still matches the roots.

    macOS spells names case-insensitively: ``resolve`` keeps the case the
    model wrote, so the on-disk spelling comes from ``fcntl`` F_GETPATH
    behind this adapter. Linux filesystems spell names case-sensitively,
    so ``resolve`` already is the on-disk spelling there; the case-folded
    comparison in ``upload_plan`` is the second layer for odd mounts.
    """
    if sys.platform != "darwin":
        return path
    fd = os.open(path, os.O_RDONLY)
    try:
        buffer = array.array("b", bytes(1024))
        fcntl.ioctl(fd, fcntl.F_GETPATH, buffer, True)
        raw = bytes(buffer).split(b"\0", 1)[0]
        return Path(os.fsdecode(raw))
    finally:
        os.close(fd)


def _mime_type(path: Path) -> str:
    """The type the browser gets for ``path``; unknown extensions are plain bytes."""
    return mimetypes.guess_type(path, strict=False)[0] or "application/octet-stream"


def read_upload(path: Path, cap: int) -> bytes | str:
    """The file's bytes, read once from its own inode; or why it cannot go.

    The open pins the inode, so a swap of the path after the checks cannot
    change what is sent; the size is checked on the open file, and the read
    never takes more than the cap.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return f"Max cannot read the file at {path}."
    try:
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        return f"Max cannot read the file at {path}."
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        return f"There is no file at {path}."
    if info.st_size > cap:
        os.close(fd)
        return f"That file is larger than {format_size(cap)}; Max cannot upload it."
    with os.fdopen(fd, "rb") as handle:
        try:
            data = handle.read(cap + 1)
        except OSError:
            return f"Max cannot read the file at {path}."
        if len(data) > cap:
            return f"That file is larger than {format_size(cap)}; Max cannot upload it."
        return data


def read_payloads(paths: list[Path], cap: int) -> list[FilePayload] | str:
    """Every file's bytes, read once each after all the checks, or why one cannot go."""
    payloads: list[FilePayload] = []
    for path in paths:
        data = read_upload(path, cap)
        if isinstance(data, str):
            return data
        payloads.append(FilePayload(name=path.name, mimeType=_mime_type(path), buffer=data))
    return payloads
