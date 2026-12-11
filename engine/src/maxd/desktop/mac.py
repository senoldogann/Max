"""Lazy PyObjC driver. All methods run on the desktop worker."""

import re
import sys
from collections.abc import Mapping, Sequence
from importlib import import_module
from typing import Protocol, cast

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity
from maxd.desktop.ax import AX, Walk, app_element, attribute, read_node, set_timeout
from maxd.desktop.input import Step
from maxd.desktop.native_input import Events, click, keyboard, scroll
from maxd.desktop.screen import DisplayAPI, require_ready
from maxd.desktop.service import (
    MAX_BUNDLE_IDS,
    SELF_CONTROL_DENIED,
    DesktopError,
    PreparedControl,
    Snapshot,
)
from maxd.desktop.view import AxNode, label_of

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{1,199}\Z")
_PROTECTED = frozenset(
    {
        "com.apple.SecurityAgent",
        "com.apple.CoreServicesUIAgent",
        "com.apple.authorizationhost",
        "com.apple.loginwindow",
        "com.apple.ScreenSaver.Engine",
        "com.apple.LocalAuthentication.UIAgent",
        "com.apple.UserNotificationCenter",
        "com.apple.systemuiserver",
        "com.apple.controlcenter",
    }
)
_MODAL_ROLES = frozenset({"AXSheet", "AXDialog"})
_MODAL_SUBROLES = frozenset({"AXDialog", "AXSystemDialog", "AXFloatingWindow"})


class RunningApp(Protocol):
    def bundleIdentifier(self) -> str | None: ...
    def localizedName(self) -> str | None: ...
    def processIdentifier(self) -> int: ...
    def activateWithOptions_(self, options: int) -> bool: ...


class Workspace(Protocol):
    def runningApplications(self) -> Sequence[RunningApp]: ...


class WorkspaceClass(Protocol):
    def sharedWorkspace(self) -> Workspace: ...


class WindowList(Protocol):
    """The Quartz window-list calls the frontmost adapter needs."""

    kCGWindowListOptionOnScreenOnly: int
    kCGWindowListExcludeDesktopElements: int
    kCGWindowLayer: str
    kCGWindowOwnerPID: str

    def CGWindowListCopyWindowInfo(
        self, option: int, relative_to_window: int
    ) -> Sequence[Mapping[str, object]] | None: ...


class RunningAppClass(Protocol):
    def runningApplicationWithProcessIdentifier_(self, pid: int) -> RunningApp | None: ...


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


class FrontmostApp:
    """Read the frontmost app live from the window server (task 164).

    NSWorkspace.frontmostApplication() stays frozen at its first answer
    in a long-running process whose main thread never runs a Cocoa run
    loop, which is exactly maxd. CGWindowListCopyWindowInfo is live on
    the desktop worker thread, so the first on-screen layer-0 window's
    owner is the front app.
    """

    def __init__(self, windows: WindowList, apps: RunningAppClass) -> None:
        self._windows = windows
        self._apps = apps

    def frontmost_app(self) -> RunningApp | None:
        windows = self._windows.CGWindowListCopyWindowInfo(
            self._windows.kCGWindowListOptionOnScreenOnly
            | self._windows.kCGWindowListExcludeDesktopElements,
            0,
        )
        if not windows:
            return None
        pid = frontmost_pid(windows, self._windows.kCGWindowLayer, self._windows.kCGWindowOwnerPID)
        if pid is None:
            return None
        return self._apps.runningApplicationWithProcessIdentifier_(pid)


class MacDriver:
    def __init__(self) -> None:
        self._native: tuple[AX, Events, DisplayAPI, WorkspaceClass, FrontmostApp] | None = None
        self._timeout_ready = False
        self._pid = 0
        self._elements: dict[int, tuple[object, AxNode]] = {}
        self._keys: dict[object, int] = {}
        self._next_key = 1

    def _interfaces(self) -> tuple[AX, Events, DisplayAPI, WorkspaceClass, FrontmostApp]:
        if self._native is None:
            if sys.platform != "darwin":
                raise DesktopError("Desktop tools are available on the Mac.")
            try:
                services = cast(AX, import_module("ApplicationServices"))
                quartz = import_module("Quartz")
                appkit = import_module("AppKit")
                workspace_class = cast(WorkspaceClass, appkit.NSWorkspace)
                frontmost = FrontmostApp(
                    cast(WindowList, quartz), cast(RunningAppClass, appkit.NSRunningApplication)
                )
            except ImportError:
                raise DesktopError("Mac accessibility support is not installed.") from None
            self._native = (
                services,
                cast(Events, quartz),
                cast(DisplayAPI, quartz),
                workspace_class,
                frontmost,
            )
        ax, _, display, _, _ = self._native
        require_ready(display, ax)
        if not self._timeout_ready:
            # The root element timeout is not inherited by its child AX handles.
            set_timeout(ax, ax.AXUIElementCreateSystemWide())
            self._timeout_ready = True
        return self._native

    def _find(
        self, workspace: WorkspaceClass, frontmost: FrontmostApp, selector: str | None
    ) -> RunningApp:
        if selector is None:
            if app := frontmost.frontmost_app():
                return app
            raise DesktopError("There is no front Mac app.")
        # Re-read per call: a cached NSWorkspace list misses later launches.
        apps = workspace.sharedWorkspace().runningApplications()
        matches = [app for app in apps if app.bundleIdentifier() == selector]
        if not matches:
            matches = [
                app for app in apps if (app.localizedName() or "").casefold() == selector.casefold()
            ]
        if len(matches) != 1:
            raise DesktopError("Choose one running Mac app by its bundle ID.")
        return matches[0]

    def _bundle(self, app: RunningApp) -> str:
        bundle = app.bundleIdentifier()
        if not bundle or not _ID.fullmatch(bundle) or bundle in _PROTECTED:
            raise DesktopError("This Mac app is not available for desktop control.")
        return bundle

    def identify(self, app: str | None) -> str:
        _, _, _, workspace, frontmost = self._interfaces()
        return self._bundle(self._find(workspace, frontmost, app))

    def read(self, app: str | None) -> Snapshot:
        ax, _, _, workspace, frontmost = self._interfaces()
        running = self._find(workspace, frontmost, app)
        pid, bundle = running.processIdentifier(), self._bundle(running)
        if app is not None and bundle != app:
            raise DesktopError("This Mac app is no longer available. Look again.")
        root = app_element(ax, pid)
        window = attribute(ax, root, "AXFocusedWindow") or attribute(ax, root, "AXMainWindow")
        if window is None:
            raise DesktopError("No accessible window is open in this Mac app.")
        walk = Walk(ax, self._keys if pid == self._pid else {}, self._next_key)
        node = walk.branch(window, 0)
        if node is None:
            raise DesktopError("The Mac app did not return an accessible window.")
        self._pid, self._keys, self._elements = pid, walk.keys, walk.elements
        self._next_key = walk.next_key
        return Snapshot(bundle, pid, node, walk.truncated)

    def _require_not_max(self, frontmost: FrontmostApp) -> RunningApp:
        """Hard-deny native input while Max itself is frontmost.

        Fails closed when no app is frontmost: without a live front app
        the guard cannot prove Max is not the target, so it refuses.
        Returns the live front app so callers reuse the same reading.
        """
        front = frontmost.frontmost_app()
        if front is None:
            raise DesktopError("There is no front Mac app.")
        if front.bundleIdentifier() in MAX_BUNDLE_IDS:
            raise DesktopError(SELF_CONTROL_DENIED)
        return front

    def focus(self, app: str) -> None:
        _, _, _, workspace, frontmost = self._interfaces()
        if app in MAX_BUNDLE_IDS:
            raise DesktopError(SELF_CONTROL_DENIED)
        self._require_not_max(frontmost)
        running = self._find(workspace, frontmost, app)
        if app != self._bundle(running):
            raise DesktopError("Focus a running Mac app by its bundle ID.")
        if not running.activateWithOptions_(0):
            raise DesktopError("The Mac app could not be brought forward.")

    def _guard(self, ax: AX, root: object, element: object, expected: AxNode) -> AxNode:
        focused = attribute(ax, root, "AXFocusedUIElement")
        if focused is not None and attribute(ax, focused, "AXSubrole") == "AXSecureTextField":
            raise DesktopError(
                "Mac desktop control is unavailable while a secure field is focused."
            )
        window = attribute(ax, root, "AXFocusedWindow")
        if window is None or attribute(ax, window, "AXSubrole") in _MODAL_SUBROLES:
            raise DesktopError("Handle the Mac dialog yourself before continuing.")
        here: object | None = element
        for _ in range(25):
            if here is None:
                break
            if (
                attribute(ax, here, "AXRole") in _MODAL_ROLES
                or attribute(ax, here, "AXSubrole") in _MODAL_SUBROLES
            ):
                raise DesktopError("Handle the Mac dialog yourself before continuing.")
            if here == window:
                break
            here = attribute(ax, here, "AXParent")
        if here != window:
            raise DesktopError("This Mac control is no longer in the focused window.")
        node = read_node(ax, element, expected.key, False)
        if (
            node.secure()
            or not node.enabled
            or (node.subrole, node.frame) != (expected.subrole, expected.frame)
        ):
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        return node

    def prepare(self, snapshot: Snapshot, key: int, step: Step) -> PreparedControl:
        ax, events, _, _, frontmost = self._interfaces()
        current = self._require_not_max(frontmost)
        if (current.processIdentifier(), self._bundle(current)) != (
            snapshot.pid,
            snapshot.app,
        ) or self._pid != snapshot.pid:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        found = self._elements.get(key)
        if found is None:
            raise DesktopError("This Mac control is no longer available. Look again.")
        element, expected = found
        root = app_element(ax, snapshot.pid)
        node = self._guard(ax, root, element, expected)

        def perform() -> None:
            # Right before native input, whatever was approved earlier.
            self._require_not_max(frontmost)
            if step.action == "click":
                click(ax, events, snapshot.pid, element, node)
            elif step.action == "scroll" and step.delta is not None:
                scroll(ax, events, snapshot.pid, element, node, step.delta)
            else:
                keyboard(ax, events, snapshot.pid, root, element, node, step)

        return PreparedControl(
            ActionIdentity(self._bundle(current), node.role, label_of(node), ()), perform
        )
