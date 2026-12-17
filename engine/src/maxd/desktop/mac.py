"""Lazy PyObjC driver. All methods run on the desktop worker."""

import os
import sys
import time
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from typing import cast

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity
from maxd.desktop.apps import AppInfo, find_running, same_bundle
from maxd.desktop.ax import AX, Walk, app_element, attribute, set_timeout
from maxd.desktop.background import AX_NOTE
from maxd.desktop.control_steps import EXTRA_CONTROLS, send_extra
from maxd.desktop.focus import bring_forward_needed, plan_focus
from maxd.desktop.front import FrontmostApp, RunningAppClass, WindowList
from maxd.desktop.input import Step
from maxd.desktop.input_guard import (
    guard_app_input,
    guard_control,
    require_not_max,
    require_not_protected,
)
from maxd.desktop.launch import Apps, Front, LaunchServices, WorkspaceClass, activate
from maxd.desktop.menus import choose_menu_item, select_option
from maxd.desktop.native_input import Events
from maxd.desktop.opening import OPEN_STOPPED, checked_sleep, open_resolved, resolve_installed
from maxd.desktop.presence import IdleAPI, idle_seconds
from maxd.desktop.protected import PROTECTED_INPUT_DENIED, app_refused
from maxd.desktop.restoring import restore_owner_focus
from maxd.desktop.screen import DisplayAPI, require_ready
from maxd.desktop.service import (
    MAX_BUNDLE_IDS,
    SELF_CONTROL_DENIED,
    DesktopError,
    DesktopRefusal,
    PreparedControl,
    ResolvedApp,
    Snapshot,
    hard_denied,
)
from maxd.desktop.sight import Picture
from maxd.desktop.types import (
    ACTION_STOPPED,
    bundle_of,
    config_readiness_error,
    input_paths_from_env,
    live_front,
    step_input,
    whole_app_identity,
)
from maxd.desktop.view import AxNode, label_of
from maxd.desktop.window_root import focused_window_key
from maxd.desktop.windows import read_tree, settle

#: Focus/open settle waits: activation is asynchronous and may be declined.
FOCUS_SETTLE_SECONDS = 1.0
OPEN_SETTLE_SECONDS = 5.0
_NOT_RUNNING = "This Mac app is not running. Open it with an open step first."


class MacDriver:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._home = Path.home()
        self._native: tuple[AX, Events, DisplayAPI, Apps, Front] | None = None
        self._timeout_ready = False
        self._pid = 0
        self._elements: dict[int, tuple[object, AxNode]] = {}
        self._keys: dict[object, int] = {}
        self._next_key = 1
        # The owner's front app and the one activated, for batch restore.
        self._restore_to: tuple[AppInfo, str] | None = None
        self._woken: set[int] = set()  # apps asked to build their AX tree
        self._closed = False
        self.paths, self._config_error = input_paths_from_env(os.environ)

    def check_ready(self) -> None:
        """The desktop readiness surface: raise when not ready (finding 14)."""
        if error := config_readiness_error(self._config_error, self.paths.config):
            raise DesktopError(error)

    def close(self) -> None:
        """Release the input paths (driver processes), once (finding 10)."""
        if self._closed:
            return
        self._closed = True
        close = getattr(self.paths, "close", None)
        if callable(close):
            close()

    def _interfaces(self) -> tuple[AX, Events, DisplayAPI, Apps, Front]:
        self.check_ready()
        if self._native is None:
            if sys.platform != "darwin":
                raise DesktopError("Desktop tools are available on the Mac.")
            try:
                services = cast(AX, import_module("ApplicationServices"))
                quartz = import_module("Quartz")
                appkit = import_module("AppKit")
                frontmost = FrontmostApp(
                    cast(WindowList, quartz), cast(RunningAppClass, appkit.NSRunningApplication)
                )
            except ImportError:
                raise DesktopError("Mac accessibility support is not installed.") from None
            self._native = (
                services,
                cast(Events, quartz),
                cast(DisplayAPI, quartz),
                LaunchServices(services, cast(WorkspaceClass, appkit.NSWorkspace), self._home),
                frontmost,
            )
            self.paths.bind_idle(lambda: idle_seconds(cast(IdleAPI, quartz)))
        ax, _, display, _, _ = self._native
        require_ready(display, ax)
        if not self._timeout_ready:
            # The root element timeout is not inherited by its child AX handles.
            set_timeout(ax, ax.AXUIElementCreateSystemWide())
            self._timeout_ready = True
        return self._native

    def _find(self, apps: Apps, frontmost: Front, selector: str | None) -> AppInfo:
        if selector is None:
            if app := frontmost.frontmost_app():
                return app
            raise DesktopError("There is no front Mac app.")
        # Re-read per call from lsappinfo: NSWorkspace misses later launches.
        found = find_running(apps.running(), selector)
        if found is None:
            raise DesktopError(_NOT_RUNNING)
        return found

    def identify(self, app: str | None) -> str:
        _, _, _, apps, frontmost = self._interfaces()
        return bundle_of(self._find(apps, frontmost, app))

    def resolve_open(self, app: str) -> ResolvedApp:
        """The app an open step resolves to, before the gate (task 323)."""
        _, _, _, apps, _ = self._interfaces()
        resolved = resolve_installed(apps, app, self._home)
        return ResolvedApp(resolved.bundle_id, resolved.name)

    def window_key(self, app: str | None) -> int | None:
        """The last walk's key for the app's focused (else main) window."""
        ax, _, _, workspace, frontmost = self._interfaces()
        running = self._find(workspace, frontmost, app)
        bundle_of(running)
        if running.pid != self._pid:
            return None
        root = app_element(ax, self._pid)
        window = attribute(ax, root, "AXFocusedWindow") or attribute(ax, root, "AXMainWindow")
        return self._keys.get(window) if window is not None else None

    def read(self, app: str | None) -> Snapshot:
        ax, _, _, apps, frontmost = self._interfaces()
        running = self._find(apps, frontmost, app)
        pid, bundle = running.pid, bundle_of(running)
        if app is not None and not same_bundle(bundle, app):
            raise DesktopError("This Mac app is no longer available. Look again.")
        root = app_element(ax, pid)
        self._wake(ax, root, pid)
        walk = Walk(ax, self._keys if pid == self._pid else {}, self._next_key)
        node = read_tree(ax, root, walk)
        self._pid, self._keys, self._elements = pid, walk.keys, walk.elements
        self._next_key = walk.next_key
        return Snapshot(bundle, pid, node, walk.truncated)

    def model_picture(self, snapshot: Snapshot, *, read_text: bool) -> Picture:
        from maxd.desktop.sight_native import capture_focused_window

        ax, _, _, apps, frontmost = self._interfaces()
        running = self._target_app(apps, frontmost, snapshot)
        if not same_bundle(bundle_of(running), snapshot.app):
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        return capture_focused_window(
            ax, snapshot, self._keys.get, self._data_dir, read_text=read_text
        )

    def _wake(self, ax: AX, root: object, pid: int) -> None:
        """First look at an app: ask Electron to build its AX tree."""
        if pid in self._woken:
            return
        self._woken.add(pid)
        if ax.AXUIElementSetAttributeValue(root, "AXManualAccessibility", True) == 0:
            settle(ax, pid)

    def _bring_forward(self, apps: Apps, frontmost: Front, owner: AppInfo, target: AppInfo) -> None:
        """Bring the target forward; the owner's app comes back after the batch."""
        bundle = bundle_of(target)
        if self._restore_to is None:
            self._restore_to = (owner, bundle)
        if not activate(
            apps, frontmost, target, FOCUS_SETTLE_SECONDS, time.monotonic, time.sleep, self._home
        ):
            raise DesktopError(f"{bundle} could not be brought forward. Try again.")

    def _bring_in(
        self,
        apps: Apps,
        frontmost: Front,
        front: AppInfo | None,
        target: AppInfo,
        settle_s: float,
        sleep: Callable[[float], None],
    ) -> str:
        """Activate a focus/open app, remembering the owner's; its bundle."""
        bundle = bundle_of(target)
        if app_refused(bundle):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
        require_not_max(front, target)
        plan = plan_focus("focus", bundle, front.bundle_id if front else None)
        # Only remember the owner's app when this step moves focus, and
        # remember it before waiting: activation is asynchronous and may land
        # only after the wait stopped, and the batch's give-back still has to
        # know whose app was in front (M44).
        moved = front is not None and plan.restore_to is not None
        self._restore_to = (front, bundle) if moved and front is not None else None
        if not activate(apps, frontmost, target, settle_s, time.monotonic, sleep, self._home):
            raise DesktopError(f"{bundle} could not be brought forward. Look again before acting.")
        return bundle

    def focus(self, app: str) -> str:
        # The hard denies run before any native interface is touched.
        if app_refused(app):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(app))
        if any(same_bundle(app, bundle) for bundle in MAX_BUNDLE_IDS):
            raise DesktopRefusal(SELF_CONTROL_DENIED, hard_denied(app))
        _, _, _, apps, frontmost = self._interfaces()
        front = live_front(frontmost)
        running = self._find(apps, frontmost, app)
        if not same_bundle(app, bundle_of(running)):
            raise DesktopError("Focus a running Mac app by its bundle ID.")
        return self._bring_in(apps, frontmost, front, running, FOCUS_SETTLE_SECONDS, time.sleep)

    def open(self, app: str, live: Callable[[], bool]) -> str:
        """Launch ``app`` when not running and activate it (see opening.py)."""
        _, _, _, apps, frontmost = self._interfaces()
        resolved = resolve_installed(apps, app, self._home)
        sleep = checked_sleep(live, time.sleep, stopped=OPEN_STOPPED)
        return open_resolved(
            apps,
            frontmost,
            resolved,
            self._home,
            lambda owner, running: self._bring_in(
                apps, frontmost, owner, running, OPEN_SETTLE_SECONDS, sleep
            ),
            FOCUS_SETTLE_SECONDS,
            sleep,
        )

    def restore_focus(self) -> str | None:
        """Put the owner's app back in front; its bundle or None.

        Runs at every batch end, so it also stops the cua driver's serve
        socket (finding 17): no same-user process may drive apps through
        it between batches."""
        try:
            remembered, self._restore_to = self._restore_to, None
            if remembered is None:
                return None
            owner, activated = remembered
            _, _, _, apps, frontmost = self._interfaces()
            return restore_owner_focus(
                apps, frontmost, owner, activated, FOCUS_SETTLE_SECONDS, self._home
            )
        finally:
            end_batch = getattr(self.paths, "end_batch", None)
            if callable(end_batch):
                end_batch()

    def _target_app(self, apps: Apps, frontmost: Front, snapshot: Snapshot) -> AppInfo:
        """The snapshot's app, still running under the same pid."""
        try:
            running = self._find(apps, frontmost, snapshot.app)
        except DesktopError:
            raise DesktopError(DESKTOP_TARGET_CHANGED) from None
        if running.pid != snapshot.pid or self._pid != snapshot.pid:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        return running

    def _leave_owner_focus(self) -> None:
        self._restore_to = None

    def prepare_drag(
        self, snapshot: Snapshot, key: int, destination: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        return self.prepare(snapshot, key, step, live, destination=destination)

    def prepare(
        self,
        snapshot: Snapshot,
        key: int,
        step: Step,
        live: Callable[[], bool],
        *,
        destination: int | None = None,
    ) -> PreparedControl:
        ax, events, _, apps, frontmost = self._interfaces()
        # Max may not drive itself; the target may sit behind other windows.
        front = live_front(frontmost)
        current = self._target_app(apps, frontmost, snapshot)
        bundle = bundle_of(current)
        require_not_max(front, current)
        if app_refused(bundle):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
        found = self._elements.get(key)
        if found is None:
            raise DesktopError("This Mac control is no longer available. Look again.")
        element, expected = found
        root = app_element(ax, snapshot.pid)
        tainted = snapshot.tainted_input
        approved = guard_control(ax, root, element, expected, live, tainted=tainted)
        extra = step.action in EXTRA_CONTROLS or bool(step.modifiers)
        other = self._elements.get(destination) if destination is not None else None
        if destination is not None and other is None:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        target_node = guard_control(ax, root, *other, live, tainted=tainted) if other else None
        fields = (target_node.role, label_of(target_node)) if target_node else ()
        identity = ActionIdentity(bundle, approved.role, label_of(approved), fields)

        def check_window() -> None:
            require_not_protected(ax, root, bundle, self._home, self._data_dir, tainted=tainted)
            window = attribute(ax, root, "AXFocusedWindow")
            if window is None or self._keys.get(window) != focused_window_key(snapshot.root):
                raise DesktopError(DESKTOP_TARGET_CHANGED)

        def bring_forward() -> AxNode:
            owner = live_front(frontmost)
            require_not_max(owner, current)
            self._bring_forward(apps, frontmost, owner, current)
            node = guard_control(ax, root, element, expected, live, tainted=tainted)
            moved = (node.role, label_of(node)) != (approved.role, label_of(approved))
            if live_front(frontmost).pid != snapshot.pid or moved:
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            require_not_protected(ax, root, bundle, self._home, self._data_dir, tainted=tainted)
            return node

        def perform() -> str:
            # Guards run right before input, before any path dispatch.
            owner = live_front(frontmost)
            require_not_max(owner, current)
            require_not_protected(ax, root, bundle, self._home, self._data_dir, tainted=tainted)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            if extra:
                if bring_forward_needed(owner.bundle_id, bundle, MAX_BUNDLE_IDS):
                    bring_forward()
                pair = (*other, target_node) if other and target_node else None
                note = send_extra(ax, events, root, snapshot.pid, step, check_window, live,
                                  (element, expected, approved), pair)  # fmt: skip
            elif step.action == "select" and step.option is not None:
                node = approved
                if bring_forward_needed(owner.bundle_id, bundle, MAX_BUNDLE_IDS):
                    node = bring_forward()
                select_option(ax, element, node, step.option, live)
                note = AX_NOTE
            else:
                native = (ax, events, frontmost)
                note = self.paths.dispatch(step_input(
                    step, snapshot, bundle, approved, element, root, native, owner,
                    bring_forward, live, self._leave_owner_focus))  # fmt: skip
            settle(ax, snapshot.pid)
            return note

        return PreparedControl(identity, perform)

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        """A menu or shortcut on the looked-at app, under the same input guards."""
        ax, events, _, apps, frontmost = self._interfaces()
        current = self._target_app(apps, frontmost, snapshot)
        bundle = bundle_of(current)
        require_not_max(live_front(frontmost), current)
        if app_refused(bundle):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
        root = app_element(ax, snapshot.pid)
        tainted = snapshot.tainted_input
        guard_app_input(ax, root, live)

        def ready() -> None:
            guard_app_input(ax, root, live)
            require_not_protected(ax, root, bundle, self._home, self._data_dir, tainted=tainted)
            if not live():
                raise DesktopError(ACTION_STOPPED)

        def bring_forward() -> None:
            owner = live_front(frontmost)
            require_not_max(owner, current)
            self._bring_forward(apps, frontmost, owner, current)
            if live_front(frontmost).pid != snapshot.pid:
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            ready()
            return None

        def perform() -> str:
            owner = live_front(frontmost)
            require_not_max(owner, current)
            ready()
            if step.action == "menu" and step.path is not None:
                if bring_forward_needed(owner.bundle_id, bundle, MAX_BUNDLE_IDS):
                    bring_forward()
                choose_menu_item(ax, root, step.path, ready)
                note = AX_NOTE
            elif step.action == "key_combo" and step.key is not None:
                native = (ax, events, frontmost)
                note = self.paths.dispatch(step_input(
                    step, snapshot, bundle, None, None, root, native, owner,
                    bring_forward, live, self._leave_owner_focus))  # fmt: skip
            else:
                raise DesktopError("This desktop step needs a reference.")
            settle(ax, snapshot.pid)
            return note

        return PreparedControl(whole_app_identity(bundle, step), perform)
