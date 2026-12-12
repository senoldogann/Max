"""Lazy PyObjC driver. All methods run on the desktop worker."""

import re
import sys
import time
from collections.abc import Mapping, Sequence
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity
from maxd.desktop.ax import AX, Walk, app_element, attribute, read_node, set_timeout
from maxd.desktop.focus import (
    bring_forward_needed,
    max_pids,
    plan_focus,
    restore_needed,
    targets_max,
    wait_for_front,
)
from maxd.desktop.input import Step
from maxd.desktop.native_input import Events, click, keyboard, scroll
from maxd.desktop.protected import (
    PROTECTED_INPUT_DENIED,
    app_refused,
    input_refused,
)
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
#: How long a focus step waits for the target to really be in front, and how
#: often it looks. Activation is asynchronous and macOS may decline it.
FOCUS_SETTLE_SECONDS = 1.0
FOCUS_POLL_SECONDS = 0.025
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


def _front_bundle(frontmost: FrontmostApp) -> str | None:
    """The bundle of the app in front right now, or ``None``."""
    front = frontmost.frontmost_app()
    return front.bundleIdentifier() if front is not None else None


def _wait_frontmost(frontmost: FrontmostApp, app: str, timeout_s: float) -> bool:
    """Whether ``app`` (a bundle id) is really the front app within ``timeout_s``.

    Call it after any activation: macOS activates asynchronously and may
    decline, so only the window server's answer counts as a focus.
    """
    return wait_for_front(
        app,
        lambda: _front_bundle(frontmost),
        time.monotonic,
        time.sleep,
        timeout_s,
        FOCUS_POLL_SECONDS,
    )


class MacDriver:
    def __init__(self, data_dir: Path) -> None:
        # The loaded settings' data dir (MAX_DATA_DIR already applied).
        self._data_dir = data_dir
        self._native: tuple[AX, Events, DisplayAPI, WorkspaceClass, FrontmostApp] | None = None
        self._timeout_ready = False
        self._pid = 0
        self._elements: dict[int, tuple[object, AxNode]] = {}
        self._keys: dict[object, int] = {}
        self._next_key = 1
        # The app the owner had in front, and the app this driver
        # activated, while a focus step's batch runs (task 138).
        self._restore_to: tuple[RunningApp, str] | None = None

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

    def window_key(self, app: str | None) -> int | None:
        """The key the last walk gave the app's current focused (else main)
        window, or ``None`` when that window was never walked: a different
        window of the same app has no key in the held snapshot."""
        ax, _, _, workspace, frontmost = self._interfaces()
        running = self._find(workspace, frontmost, app)
        self._bundle(running)
        if running.processIdentifier() != self._pid:
            return None
        root = app_element(ax, self._pid)
        window = attribute(ax, root, "AXFocusedWindow") or attribute(ax, root, "AXMainWindow")
        return self._keys.get(window) if window is not None else None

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

    def _live_front(self, frontmost: FrontmostApp) -> RunningApp:
        """The live front app; fails closed when none can be read."""
        front = frontmost.frontmost_app()
        if front is None:
            raise DesktopError("There is no front Mac app.")
        return front

    def _require_not_max(self, front: RunningApp, target: RunningApp) -> None:
        """Hard-deny input whose target is Max itself, by bundle id and by pid.

        The pid check uses the live front app: when Max is in front, its pid
        is refused whatever bundle id the target reports. Max being in front
        is no reason to refuse otherwise: input is pid-targeted, and the
        target is brought forward first (task 208).
        """
        pids = max_pids([(front.bundleIdentifier(), front.processIdentifier())], MAX_BUNDLE_IDS)
        if targets_max(target.bundleIdentifier(), target.processIdentifier(), MAX_BUNDLE_IDS, pids):
            raise DesktopError(SELF_CONTROL_DENIED)

    def _require_not_protected(self, ax: AX, root: object, bundle: str) -> None:
        """Hard-deny native input into a protected document or app (task 226).

        Read live, right before the input: the focused window's
        AXDocument decides, so a document opened or swapped in after
        the look (or after an approval) is still refused. The refusal
        is the fixed message; it echoes neither the path nor the text
        that would have been typed.
        """
        window = attribute(ax, root, "AXFocusedWindow")
        # No focused window (a menu bar extra, the Dock) means no
        # document to protect; the app-level refusal still runs.
        document = attribute(ax, window, "AXDocument") if window is not None else None
        if input_refused(bundle, document, Path.home(), self._data_dir):
            raise DesktopError(PROTECTED_INPUT_DENIED)

    def _bring_forward(
        self, frontmost: FrontmostApp, owner: RunningApp, target: RunningApp
    ) -> None:
        """Bring the target forward while Max is in front; Max comes back after the batch."""
        bundle = self._bundle(target)
        if not target.activateWithOptions_(0):
            raise DesktopError("The Mac app could not be brought forward. Try again.")
        # Keep the first app the owner had in front across a batch's steps, and
        # remember it before waiting, so a late activation still gives focus back.
        if self._restore_to is None:
            self._restore_to = (owner, bundle)
        if not _wait_frontmost(frontmost, bundle, FOCUS_SETTLE_SECONDS):
            raise DesktopError(f"{bundle} did not come to the front. Try again.")

    def focus(self, app: str) -> None:
        if app_refused(app):
            raise DesktopError(PROTECTED_INPUT_DENIED)
        _, _, _, workspace, frontmost = self._interfaces()
        if app in MAX_BUNDLE_IDS:
            raise DesktopError(SELF_CONTROL_DENIED)
        front = self._live_front(frontmost)
        running = self._find(workspace, frontmost, app)
        if app != self._bundle(running):
            raise DesktopError("Focus a running Mac app by its bundle ID.")
        self._require_not_max(front, running)
        plan = plan_focus("focus", app, front.bundleIdentifier())
        if not running.activateWithOptions_(0):
            raise DesktopError("The Mac app could not be brought forward.")
        if not _wait_frontmost(frontmost, app, FOCUS_SETTLE_SECONDS):
            raise DesktopError(f"{app} did not come to the front. Look again before acting.")
        # Only remember the owner's app when this step really moved focus.
        self._restore_to = (front, app) if plan.restore_to is not None else None

    def restore_focus(self) -> str | None:
        """Put the app the owner had in front back in front; its bundle or None.

        Only when the app this step activated is still in front: an owner
        who moved on by hand keeps the app they chose. A restore that cannot
        activate the owner's app raises, so the caller never reports a focus
        that did not happen.
        """
        remembered, self._restore_to = self._restore_to, None
        if remembered is None:
            return None
        owner, activated = remembered
        _, _, _, _, frontmost = self._interfaces()
        front = frontmost.frontmost_app()
        if not restore_needed(
            owner.bundleIdentifier(), activated, front.bundleIdentifier() if front else None
        ):
            return None
        bundle = owner.bundleIdentifier()
        if not bundle:
            return None
        if not owner.activateWithOptions_(0) or not _wait_frontmost(
            frontmost, bundle, FOCUS_SETTLE_SECONDS
        ):
            raise DesktopError("The Mac app the owner had in front could not be brought back.")
        return bundle

    def _target_app(
        self, workspace: WorkspaceClass, frontmost: FrontmostApp, snapshot: Snapshot
    ) -> RunningApp:
        """The snapshot's app, still running under the same pid."""
        try:
            running = self._find(workspace, frontmost, snapshot.app)
        except DesktopError:
            raise DesktopError(DESKTOP_TARGET_CHANGED) from None
        if running.processIdentifier() != snapshot.pid or self._pid != snapshot.pid:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        return running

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
        ax, events, _, workspace, frontmost = self._interfaces()
        # Max may not drive itself. The target app may sit behind other
        # windows, because AX actions and pid-targeted events reach
        # background apps (task 138); only Max in front brings it forward.
        front = self._live_front(frontmost)
        current = self._target_app(workspace, frontmost, snapshot)
        bundle = self._bundle(current)
        self._require_not_max(front, current)
        if app_refused(bundle):
            raise DesktopError(PROTECTED_INPUT_DENIED)
        found = self._elements.get(key)
        if found is None:
            raise DesktopError("This Mac control is no longer available. Look again.")
        element, expected = found
        root = app_element(ax, snapshot.pid)
        node = self._guard(ax, root, element, expected)

        def perform() -> None:
            # Right before native input, whatever was approved earlier:
            # an approval card answered in Max's window leaves Max in front.
            owner = self._live_front(frontmost)
            self._require_not_max(owner, current)
            self._require_not_protected(ax, root, bundle)
            if bring_forward_needed(owner.bundleIdentifier(), bundle, MAX_BUNDLE_IDS):
                self._bring_forward(frontmost, owner, current)
            if step.action == "click":
                click(ax, events, snapshot.pid, element, node)
            elif step.action == "scroll" and step.delta is not None:
                scroll(ax, events, snapshot.pid, element, node, step.delta)
            else:
                keyboard(ax, events, snapshot.pid, root, element, node, step)

        return PreparedControl(ActionIdentity(bundle, node.role, label_of(node), ()), perform)
