"""The live front app, read from the window server (task 164).

NSWorkspace.frontmostApplication() stays frozen at its first answer in a
long-running process whose main thread never runs a Cocoa run loop, which
is exactly maxd. CGWindowListCopyWindowInfo is live on the desktop worker
thread, so the first on-screen layer-0 window's owner is the front app.
"""

from collections.abc import Mapping, Sequence
from typing import Protocol

from maxd.desktop.apps import AppInfo


class _Url(Protocol):
    def path(self) -> str | None: ...


class RunningApp(Protocol):
    def bundleIdentifier(self) -> str | None: ...
    def localizedName(self) -> str | None: ...
    def processIdentifier(self) -> int: ...
    def bundleURL(self) -> _Url | None: ...
    def activationPolicy(self) -> int: ...


class RunningAppClass(Protocol):
    def runningApplicationWithProcessIdentifier_(self, pid: int) -> RunningApp | None: ...


class WindowList(Protocol):
    """The Quartz window-list calls the frontmost adapter needs."""

    kCGWindowListOptionOnScreenOnly: int
    kCGWindowListExcludeDesktopElements: int
    kCGWindowLayer: str
    kCGWindowOwnerPID: str

    def CGWindowListCopyWindowInfo(
        self, option: int, relative_to_window: int
    ) -> Sequence[Mapping[str, object]] | None: ...


def frontmost_pid(
    windows: Sequence[Mapping[str, object]], layer_key: str, pid_key: str
) -> int | None:
    """Owner pid of the first on-screen layer-0 window, front to back."""
    for window in windows:
        if window.get(layer_key) == 0:
            pid = window.get(pid_key)
            # PyObjC hands numbers back as int subclasses (OC_PythonLong).
            if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
                return None
            return int(pid)
    return None


def owns_window(
    windows: Sequence[Mapping[str, object]], layer_key: str, pid_key: str, pid: int
) -> bool:
    """Whether ``pid`` owns any on-screen layer-0 window."""
    return any(window.get(layer_key) == 0 and window.get(pid_key) == pid for window in windows)


class FrontmostApp:
    """Read the front app live: its pid, and what that pid runs."""

    def __init__(self, windows: WindowList, apps: RunningAppClass) -> None:
        self._windows = windows
        self._apps = apps

    def _on_screen(self) -> Sequence[Mapping[str, object]]:
        windows = self._windows.CGWindowListCopyWindowInfo(
            self._windows.kCGWindowListOptionOnScreenOnly
            | self._windows.kCGWindowListExcludeDesktopElements,
            0,
        )
        return windows or ()

    def front_pid(self) -> int | None:
        return frontmost_pid(
            self._on_screen(), self._windows.kCGWindowLayer, self._windows.kCGWindowOwnerPID
        )

    def has_window(self, pid: int) -> bool:
        """Whether ``pid`` shows an on-screen window the front check can see."""
        return owns_window(
            self._on_screen(), self._windows.kCGWindowLayer, self._windows.kCGWindowOwnerPID, pid
        )

    def frontmost_app(self) -> AppInfo | None:
        pid = self.front_pid()
        if pid is None:
            return None
        running = self._apps.runningApplicationWithProcessIdentifier_(pid)
        if running is None:
            return None
        url = running.bundleURL()
        path = url.path() if url is not None else None
        # NSApplicationActivationPolicyRegular is 0; accessory and
        # prohibited apps are background agents and helpers.
        return AppInfo(
            pid,
            running.localizedName() or "",
            running.bundleIdentifier(),
            "",
            path or "",
            running.activationPolicy() == 0,
        )
