"""Launch Services and accessibility adapter for opening and raising apps (task 323).

Thin: the rules live in ``maxd.desktop.apps``. Every call runs on the desktop
worker thread, so its waits never block the event loop.

Resolving a selector launches nothing: a bundle ID goes through
``NSWorkspace.URLsForApplicationsWithBundleIdentifier_`` (every installed
copy), a name through a scan of the allowed app folders with
``fullPathForApplication_`` as the fallback for a localized name the scan
cannot see. Either way the candidate's real bundle ID and type come from
its Info.plist, and ``choose_installed`` decides.
"""

import logging
import plistlib
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, cast

from maxd.desktop.app_id import is_bundle_id
from maxd.desktop.apps import (
    ALLOWED_APP_ROOTS,
    FINDER_PATH,
    Activation,
    AppInfo,
    InstalledApp,
    OpenResult,
    allowed_root_name,
    bring_to_front,
    find_running,
    is_running,
    launch_arguments,
    launch_with_retry,
    parse_lsappinfo,
    same_bundle,
    wait_until,
)
from maxd.desktop.ax import AX, app_element, attribute
from maxd.desktop.service import DesktopError

_LOG = logging.getLogger(__name__)
_OPEN = "/usr/bin/open"
_LSAPPINFO = "/usr/bin/lsappinfo"
#: One ``lsappinfo`` call and one ``open`` call: a tool the model waits on
#: must fail in seconds, not half a minute (task 323).
LSAPPINFO_TIMEOUT_SECONDS = 5.0
OPEN_TIMEOUT_SECONDS = 10.0
#: How often an activation reads the front pid.
FOCUS_POLL_SECONDS = 0.025
#: How long a launched app may take to be listed, and how often the list is
#: read (one ``lsappinfo`` run each).
LAUNCH_SETTLE_SECONDS = 15.0
LAUNCH_POLL_SECONDS = 0.1
#: Right after a quit, Launch Services still sees the old process (-600).
LAUNCH_ATTEMPTS = 6
LAUNCH_RETRY_SECONDS = 0.5


def _run(arguments: Sequence[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            list(arguments),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        _LOG.warning(
            "desktop_command_timed_out",
            extra={"command": arguments[0], "timeout_s": timeout_s},
        )
        raise DesktopError("The Mac did not answer in time. Try again.") from None


class _Url(Protocol):
    def path(self) -> str | None: ...


class _Workspace(Protocol):
    def URLsForApplicationsWithBundleIdentifier_(self, bundle_id: str) -> Sequence[_Url] | None: ...

    def fullPathForApplication_(self, name: str) -> str | None: ...


class WorkspaceClass(Protocol):
    """The ``NSWorkspace`` class, as the resolver needs it."""

    def sharedWorkspace(self) -> _Workspace: ...


def _truthy(value: object) -> bool:
    """An Info.plist flag: a bool, or the string forms plists also carry."""
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.casefold() in {"1", "true", "yes"}


def installed_at(path: str) -> InstalledApp | None:
    """The installed app at ``path``, from its Info.plist; ``None`` unreadable.

    The path is resolved first, so a bundle symlinked into an allowed
    folder from elsewhere counts as where it really sits.
    """
    path = str(Path(path).resolve())
    try:
        with (Path(path) / "Contents" / "Info.plist").open("rb") as plist_file:
            info: object = plistlib.load(plist_file)
    except (OSError, plistlib.InvalidFileException):
        return None
    if not isinstance(info, dict):
        return None
    values = cast(dict[str, object], info)
    bundle_id = values.get("CFBundleIdentifier")
    if not isinstance(bundle_id, str) or not bundle_id:
        return None
    name = values.get("CFBundleDisplayName") or values.get("CFBundleName")
    regular = not _truthy(values.get("LSUIElement")) and not _truthy(values.get("LSBackgroundOnly"))
    return InstalledApp(
        path,
        bundle_id,
        name if isinstance(name, str) and name else Path(path).stem,
        regular,
    )


def _log_unreadable(paths: Sequence[str], home: Path) -> None:
    """One line per allowed root for bundles whose Info.plist could not be read.

    The root and the count, never a path: a bundle under ``~/Applications``
    carries the owner's user name in its full path (task 323 round 2).
    """
    counts = Counter(allowed_root_name(path, home) for path in paths)
    for root, count in counts.items():
        _LOG.warning("desktop_app_plist_unreadable", extra={"root": root, "count": count})


class LaunchServices:
    """The running list, resolving, launching, and the accessibility raise."""

    def __init__(self, ax: AX, workspace: WorkspaceClass, home: Path) -> None:
        self._ax = ax
        self._workspace = workspace
        self._home = home

    def running(self) -> tuple[AppInfo, ...]:
        """Every registered app, live: NSWorkspace goes stale without a run loop."""
        done = _run([_LSAPPINFO, "list"], LSAPPINFO_TIMEOUT_SECONDS)
        if done.returncode != 0:
            _LOG.warning("desktop_lsappinfo_failed", extra={"returncode": done.returncode})
            raise DesktopError("The running Mac apps could not be read.")
        return parse_lsappinfo(done.stdout)

    def installed(self, selector: str) -> tuple[InstalledApp, ...]:
        """Every installed copy ``selector`` names, launching nothing."""
        if is_bundle_id(selector):
            urls = self._workspace.sharedWorkspace().URLsForApplicationsWithBundleIdentifier_(
                selector
            )
            paths = [path for path in (url.path() for url in urls or ()) if path]
            found = [installed_at(path) for path in paths]
            _log_unreadable(
                [path for path, app in zip(paths, found, strict=True) if app is None], self._home
            )
            return tuple(app for app in found if app is not None)
        found = self._named(selector)
        if found:
            return found
        # A localized name the folder scan cannot see; Launch Services can.
        path = self._workspace.sharedWorkspace().fullPathForApplication_(selector)
        app = installed_at(path) if path else None
        if path and app is None:
            _log_unreadable([path], self._home)
        return (app,) if app is not None else ()

    def _named(self, name: str) -> tuple[InstalledApp, ...]:
        """Installed apps in the allowed folders whose name matches ``name``.

        The bundle's file name and its Info.plist names, case-folded, at
        the top of each folder and one subfolder down (Utilities); never
        inside another bundle, where the helpers live.
        """
        wanted = name.casefold()
        matches: list[InstalledApp] = []
        unreadable: list[str] = []
        bundles: list[Path] = []
        for root in ALLOWED_APP_ROOTS:
            folder = self._home / "Applications" if root.startswith("~/") else Path(root)
            bundles.extend(_bundles_in(folder))
        # Finder by name too, at its one allowed path; the rest of
        # CoreServices is never scanned (task 323 round 2).
        if Path(FINDER_PATH).is_dir():
            bundles.append(Path(FINDER_PATH))
        for bundle in bundles:
            app = installed_at(str(bundle))
            if app is None:
                unreadable.append(str(bundle))
                continue
            names = {bundle.stem.casefold(), app.name.casefold()}
            if wanted in names:
                matches.append(app)
        _log_unreadable(unreadable, self._home)
        return tuple(matches)

    def launch(self, path: str, background: bool, bundle_id: str) -> None:
        """``open [-g] <path>`` for the exact resolved bundle, retried while it quits."""
        arguments = launch_arguments(path, background)

        def run_open() -> OpenResult:
            done = _run([_OPEN, *arguments], OPEN_TIMEOUT_SECONDS)
            if done.returncode != 0:
                # The bundle ID and its allowed root, never the path,
                # which carries the owner's user name (task 323 round 2).
                _LOG.warning(
                    "desktop_open_failed",
                    extra={
                        "bundle_id": bundle_id,
                        "root": allowed_root_name(path, self._home),
                        "background": background,
                        "returncode": done.returncode,
                    },
                )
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


def _bundles_in(folder: Path) -> list[Path]:
    """The ``.app`` bundles in ``folder`` and one subfolder down."""
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return []
    bundles = [entry for entry in entries if entry.suffix.casefold() == ".app"]
    for entry in entries:
        if entry.suffix.casefold() == ".app" or not entry.is_dir():
            continue
        try:
            bundles.extend(
                child for child in sorted(entry.iterdir()) if child.suffix.casefold() == ".app"
            )
        except OSError:
            continue
    return bundles


class Apps(Protocol):
    """Resolving, the running list, launching and the raise (``LaunchServices``)."""

    def running(self) -> Sequence[AppInfo]: ...
    def installed(self, selector: str) -> Sequence[InstalledApp]: ...
    def launch(self, path: str, background: bool, bundle_id: str) -> None: ...
    def raise_app(self, pid: int) -> None: ...


class Front(Protocol):
    """The live front app (``FrontmostApp``)."""

    def front_pid(self) -> int | None: ...
    def frontmost_app(self) -> AppInfo | None: ...


def activate(
    apps: Apps,
    frontmost: Front,
    app: AppInfo,
    settle_s: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    home: Path,
) -> bool:
    """Bring ``app`` forward by AX, then Launch Services; never activateWithOptions_.

    The Launch Services fallback reopens the app's exact bundle path, and
    only while its pid is still running: an app that quit meanwhile is
    never relaunched, and a different copy is never opened instead.
    Polls with a deadline on the desktop worker thread, never the event loop.
    """

    def wait(done: Callable[[], bool], timeout_s: float) -> bool:
        return wait_until(done, clock, sleep, timeout_s, FOCUS_POLL_SECONDS)

    def reopen() -> bool:
        current = next((entry for entry in apps.running() if entry.pid == app.pid), None)
        if current is None or not current.path:
            _LOG.warning(
                "desktop_activation_fallback_skipped",
                extra={"pid": app.pid, "bundle_id": app.bundle_id},
            )
            return False
        _LOG.warning(
            "desktop_activation_fell_back",
            extra={
                "pid": app.pid,
                "bundle_id": app.bundle_id,
                "root": allowed_root_name(current.path, home),
            },
        )
        apps.launch(current.path, False, app.bundle_id or "")
        return True

    effects = Activation(frontmost.front_pid, lambda: apps.raise_app(app.pid), reopen, wait)
    return bring_to_front(app.pid, effects, settle_s)


def wait_running(
    apps: Apps,
    bundle_id: str,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> AppInfo:
    """The app with ``bundle_id`` once Launch Services has listed it."""
    found: list[AppInfo] = []

    def listed() -> bool:
        app = find_running(apps.running(), bundle_id)
        if app is not None:
            found.append(app)
        return app is not None

    if not wait_until(listed, clock, sleep, LAUNCH_SETTLE_SECONDS, LAUNCH_POLL_SECONDS):
        raise DesktopError(f"{bundle_id} did not start. Try again.")
    return found[-1]


def still_running(apps: Apps, pid: int) -> bool:
    """Whether ``pid`` is still listed: a crashed launch fails at once."""
    return is_running(apps.running(), pid)


def give_focus_back(
    apps: Apps,
    frontmost: Front,
    owner: AppInfo | None,
    bundle: str,
    settle_s: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    home: Path,
) -> str | None:
    """After a failed open, put the owner's front app back; a note if not.

    Only when the app that failed to open is the one in front now (it
    stole focus while starting): an owner who moved on by hand keeps
    their choice. A previous app that quit meanwhile is left closed,
    never relaunched.
    """
    if owner is None:
        return None
    front = frontmost.frontmost_app()
    if front is None or front.pid == owner.pid:
        return None
    if not same_bundle(front.bundle_id, bundle):
        return None
    if not is_running(apps.running(), owner.pid):
        _LOG.warning(
            "desktop_restore_skipped",
            extra={"pid": owner.pid, "bundle_id": owner.bundle_id, "reason": "not_running"},
        )
        return " The app you had in front is no longer running, so it was left closed."
    if activate(apps, frontmost, owner, settle_s, clock, sleep, home):
        return None
    _LOG.warning("desktop_restore_failed", extra={"pid": owner.pid, "bundle_id": owner.bundle_id})
    return " The app you had in front could not be brought back."
