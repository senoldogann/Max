"""The Max.app bundle that started this maxd, for the file tools to refuse (task 322, L4).

MaxAgent, the launcher inside ``Max.app/Contents/Library/LoginItems``, is
maxd's parent and passes it a fixed, minimal environment, so the bundle is
read from the parent's executable path (``proc_pidpath``). A maxd started
any other way (a terminal, a test) has no running bundle: None.
"""

import ctypes
import os
import sys
from pathlib import Path

#: Where MaxAgent sits inside the Max.app bundle.
AGENT_IN_BUNDLE = "/Contents/Library/LoginItems/MaxAgent.app/"
#: PROC_PIDPATHINFO_MAXSIZE: 4 * MAXPATHLEN.
_PID_PATH_BYTES = 4 * 1024


def bundle_of(executable: str) -> Path | None:
    """The Max.app bundle holding MaxAgent at ``executable``, or None."""
    head, found, _ = executable.partition(AGENT_IN_BUNDLE)
    return Path(head) if found and head else None


def parent_executable() -> str | None:
    """The executable path of this process's parent, or None off macOS. Blocking."""
    if sys.platform != "darwin":
        return None
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    buffer = ctypes.create_string_buffer(_PID_PATH_BYTES)
    length = int(libproc.proc_pidpath(os.getppid(), buffer, _PID_PATH_BYTES))
    if length <= 0:
        number = ctypes.get_errno()
        raise OSError(number, f"proc_pidpath failed for the parent process: {os.strerror(number)}")
    return os.fsdecode(buffer.raw[:length])


def running_bundle() -> Path | None:
    """The Max.app bundle whose MaxAgent started this maxd, or None. Blocking."""
    executable = parent_executable()
    return None if executable is None else bundle_of(executable)
