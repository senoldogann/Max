"""Launch Services and accessibility adapter for opening and raising apps (task 323).

Thin: the rules live in ``maxd.desktop.apps``. Every call runs on the desktop
worker thread, so its waits never block the event loop.
"""

import subprocess
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from maxd.desktop.apps import (
    Activation,
    AppInfo,
    OpenResult,
    bring_to_front,
    find_running,
    launch_with_retry,
    parse_lsappinfo,
    wait_until,
)
from maxd.desktop.ax import AX, app_element, attribute
from maxd.desktop.service import DesktopError

_OPEN = "/usr/bin/open"
_LSAPPINFO = "/usr/bin/lsappinfo"
COMMAND_TIMEOUT_SECONDS = 30.0
#: How often an activation reads the front pid.
FOCUS_POLL_SECONDS = 0.025
#: How long a launched app may take to be listed, and how often the list is
#: read (one ``lsappinfo`` run each).
LAUNCH_SETTLE_SECONDS = 15.0
LAUNCH_POLL_SECONDS = 0.1
#: Right after a quit, Launch Services still sees the old process (-600).
LAUNCH_ATTEMPTS = 6
LAUNCH_RETRY_SECONDS = 0.5


def _run(arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(arguments),
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise DesktopError("The Mac did not answer in time. Try again.") from None


class LaunchServices:
    """The running list, launching, and the accessibility raise."""

    def __init__(self, ax: AX) -> None:
        self._ax = ax

    def running(self) -> tuple[AppInfo, ...]:
        """Every registered app, live: NSWorkspace goes stale without a run loop."""
        done = _run([_LSAPPINFO, "list"])
        if done.returncode != 0:
            raise DesktopError("The running Mac apps could not be read.")
        return parse_lsappinfo(done.stdout)

    def launch(self, arguments: tuple[str, str]) -> None:
        """``open -b <bundle>`` or ``open -a <name>``, retried while the app quits."""

        def run_open() -> OpenResult:
            done = _run([_OPEN, *arguments])
            return OpenResult(done.returncode, done.stderr)

        launch_with_retry(run_open, time.sleep, LAUNCH_ATTEMPTS, LAUNCH_RETRY_SECONDS)

    def raise_app(self, pid: int) -> None:
        """Set AXFrontmost and raise the main window; the caller verifies the result.

        A refusal here is not final: the caller reads the front pid, then
        asks Launch Services. So status codes are not checked.
        """
        try:
            element = app_element(self._ax, pid)
            self._ax.AXUIElementSetAttributeValue(element, "AXFrontmost", True)
            window = attribute(self._ax, element, "AXMainWindow")
        except DesktopError:
            return
        if window is not None:
            self._ax.AXUIElementPerformAction(window, "AXRaise")


class Apps(Protocol):
    """The running list, launching and the accessibility raise (``LaunchServices``)."""

    def running(self) -> Sequence[AppInfo]: ...
    def launch(self, arguments: tuple[str, str]) -> None: ...
    def raise_app(self, pid: int) -> None: ...


class Front(Protocol):
    """The live front app (``FrontmostApp``)."""

    def front_pid(self) -> int | None: ...
    def frontmost_app(self) -> AppInfo | None: ...


def activate(apps: Apps, frontmost: Front, app: AppInfo, bundle: str, settle_s: float) -> bool:
    """Bring ``app`` forward by AX, then Launch Services; never activateWithOptions_.

    Polls with a deadline on the desktop worker thread, never the event loop.
    """

    def wait(done: Callable[[], bool], timeout_s: float) -> bool:
        return wait_until(done, time.monotonic, time.sleep, timeout_s, FOCUS_POLL_SECONDS)

    effects = Activation(
        frontmost.front_pid,
        lambda: apps.raise_app(app.pid),
        lambda: apps.launch(("-b", bundle)),
        wait,
    )
    return bring_to_front(app.pid, effects, settle_s)


def wait_running(apps: Apps, selector: str) -> AppInfo:
    """The app ``selector`` names once Launch Services has listed it."""
    found: list[AppInfo] = []

    def listed() -> bool:
        app = find_running(apps.running(), selector)
        if app is not None:
            found.append(app)
        return app is not None

    if not wait_until(
        listed, time.monotonic, time.sleep, LAUNCH_SETTLE_SECONDS, LAUNCH_POLL_SECONDS
    ):
        raise DesktopError("The Mac app did not start. Try again.")
    return found[-1]
