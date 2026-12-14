"""Lazy PyObjC driver. All methods run on the desktop worker."""

import re
import sys
import time
from collections.abc import Callable
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import cast

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity
from maxd.desktop.app_id import NOT_AN_APP, is_app_identifier, is_bundle_id
from maxd.desktop.apps import (
    AppInfo,
    InstalledApp,
    choose_installed,
    find_running,
    names_max,
    refusal_message,
    same_bundle,
)
from maxd.desktop.ax import AX, Walk, app_element, attribute, set_timeout
from maxd.desktop.control_steps import EXTRA_CONTROLS, bound_endpoint, dispatch_extra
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
from maxd.desktop.native_input import Events, click, keyboard, scroll, send_chord
from maxd.desktop.opening import OPEN_STOPPED, checked_sleep, open_resolved
from maxd.desktop.pointer_gestures import PointerEvents
from maxd.desktop.protected import (
    PROTECTED_INPUT_DENIED,
    app_refused,
    system_refused,
)
from maxd.desktop.restoring import restore_owner_focus
from maxd.desktop.screen import DisplayAPI, require_ready
from maxd.desktop.service import (
    ACTION_STOPPED,
    MAX_BUNDLE_IDS,
    SELF_CONTROL_DENIED,
    DesktopError,
    DesktopRefusal,
    PreparedControl,
    ResolvedApp,
    Snapshot,
    hard_denied,
    whole_app_identity,
)
from maxd.desktop.view import AxNode, label_of
from maxd.desktop.window_root import focused_window_key
from maxd.desktop.windows import read_tree, settle

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{1,199}\Z")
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
        self._restore_to: tuple[AppInfo, str] | None = None
        self._woken: set[int] = set()

    def _interfaces(self) -> tuple[AX, Events, DisplayAPI, Apps, Front]:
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

    def _bundle(self, app: AppInfo) -> str:
        bundle = app.bundle_id
        if bundle and system_refused(bundle):
            raise DesktopRefusal(
                "This Mac app is not available for desktop control.", hard_denied(bundle)
            )
        if not bundle or not _ID.fullmatch(bundle):
            raise DesktopError("This Mac app is not available for desktop control.")
        return bundle

    def identify(self, app: str | None) -> str:
        _, _, _, apps, frontmost = self._interfaces()
        return self._bundle(self._find(apps, frontmost, app))

    def _resolve(self, apps: Apps, app: str) -> InstalledApp:
        """The one installed app ``app`` may open; refusals run on its real ID."""
        if not is_app_identifier(app):
            raise DesktopError(NOT_AN_APP)
        if names_max(app):
            raise DesktopRefusal(SELF_CONTROL_DENIED, hard_denied())
        if is_bundle_id(app) and (refusal := refusal_message(app)) is not None:
            # A refused ID is refused even when no copy is installed, so
            # the answer stays "do not retry", never "not installed".
            raise DesktopRefusal(refusal, hard_denied(app))
        return choose_installed(app, apps.installed(app), self._home)

    def resolve_open(self, app: str) -> ResolvedApp:
        """The app an open step resolves to, before the gate (task 323)."""
        _, _, _, apps, _ = self._interfaces()
        resolved = self._resolve(apps, app)
        return ResolvedApp(resolved.bundle_id, resolved.name)

    def window_key(self, app: str | None) -> int | None:
        """The key the last walk gave the app's current focused (else main)
        window, or ``None`` when that window was never walked: a different
        window of the same app has no key in the held snapshot."""
        ax, _, _, workspace, frontmost = self._interfaces()
        running = self._find(workspace, frontmost, app)
        self._bundle(running)
        if running.pid != self._pid:
            return None
        root = app_element(ax, self._pid)
        window = attribute(ax, root, "AXFocusedWindow") or attribute(ax, root, "AXMainWindow")
        return self._keys.get(window) if window is not None else None

    def read(self, app: str | None) -> Snapshot:
        ax, _, _, apps, frontmost = self._interfaces()
        running = self._find(apps, frontmost, app)
        pid, bundle = running.pid, self._bundle(running)
        if app is not None and not same_bundle(bundle, app):
            raise DesktopError("This Mac app is no longer available. Look again.")
        root = app_element(ax, pid)
        self._wake(ax, root, pid)
        walk = Walk(ax, self._keys if pid == self._pid else {}, self._next_key)
        node = read_tree(ax, root, walk)
        self._pid, self._keys, self._elements = pid, walk.keys, walk.elements
        self._next_key = walk.next_key
        return Snapshot(bundle, pid, node, walk.truncated)

    def _wake(self, ax: AX, root: object, pid: int) -> None:
        """On the first look at an app, ask Electron to build its accessibility tree.

        Electron builds it lazily, on AXManualAccessibility; other apps
        refuse the attribute, and only an app that took it is waited on.
        """
        if pid in self._woken:
            return
        self._woken.add(pid)
        if ax.AXUIElementSetAttributeValue(root, "AXManualAccessibility", True) == 0:
            settle(ax, pid)

    def _live_front(self, frontmost: Front) -> AppInfo:
        """The live front app; fails closed when none can be read."""
        front = frontmost.frontmost_app()
        if front is None:
            raise DesktopError("There is no front Mac app.")
        return front

    def _bring_forward(self, apps: Apps, frontmost: Front, owner: AppInfo, target: AppInfo) -> None:
        """Bring the target forward while Max is in front; Max comes back after the batch."""
        bundle = self._bundle(target)
        # Keep the first app the owner had in front across a batch's steps, and
        # remember it before waiting, so a late activation still gives focus back.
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
        """Activate a focus or open step's app and remember the owner's; its bundle."""
        bundle = self._bundle(target)
        if app_refused(bundle):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
        require_not_max(front, target)
        plan = plan_focus("focus", bundle, front.bundle_id if front else None)
        if not activate(apps, frontmost, target, settle_s, time.monotonic, sleep, self._home):
            raise DesktopError(f"{bundle} could not be brought forward. Look again before acting.")
        # Only remember the owner's app when this step really moved focus.
        moved = front is not None and plan.restore_to is not None
        self._restore_to = (front, bundle) if moved and front is not None else None
        return bundle

    def focus(self, app: str) -> str:
        # The hard denies run before any native interface is touched.
        if app_refused(app):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(app))
        if any(same_bundle(app, bundle) for bundle in MAX_BUNDLE_IDS):
            raise DesktopRefusal(SELF_CONTROL_DENIED, hard_denied(app))
        _, _, _, apps, frontmost = self._interfaces()
        front = self._live_front(frontmost)
        running = self._find(apps, frontmost, app)
        if not same_bundle(app, self._bundle(running)):
            raise DesktopError("Focus a running Mac app by its bundle ID.")
        return self._bring_in(apps, frontmost, front, running, FOCUS_SETTLE_SECONDS, time.sleep)

    def open(self, app: str, live: Callable[[], bool]) -> str:
        """Launch ``app`` (a bundle ID or name) when it is not running, and activate it.

        The selector resolves to one installed bundle first; the launch
        sequence and giving the owner's front app back on any failure
        live in ``maxd.desktop.opening``. ``live`` is read between polls,
        so a stopped run frees the desktop worker at the next poll.
        """
        _, _, _, apps, frontmost = self._interfaces()
        resolved = self._resolve(apps, app)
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
        """Put the app the owner had in front back in front; its bundle or None."""
        remembered, self._restore_to = self._restore_to, None
        if remembered is None:
            return None
        owner, activated = remembered
        _, _, _, apps, frontmost = self._interfaces()
        return restore_owner_focus(
            apps, frontmost, owner, activated, FOCUS_SETTLE_SECONDS, self._home
        )

    def _target_app(self, apps: Apps, frontmost: Front, snapshot: Snapshot) -> AppInfo:
        """The snapshot's app, still running under the same pid."""
        try:
            running = self._find(apps, frontmost, snapshot.app)
        except DesktopError:
            raise DesktopError(DESKTOP_TARGET_CHANGED) from None
        if running.pid != snapshot.pid or self._pid != snapshot.pid:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        return running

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
        front = self._live_front(frontmost)
        current = self._target_app(apps, frontmost, snapshot)
        bundle = self._bundle(current)
        require_not_max(front, current)
        if app_refused(bundle):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
        found = self._elements.get(key)
        if found is None:
            raise DesktopError("This Mac control is no longer available. Look again.")
        element, expected = found
        root = app_element(ax, snapshot.pid)
        approved = guard_control(ax, root, element, expected, live)
        extra = step.action in EXTRA_CONTROLS or bool(step.modifiers)
        other = self._elements.get(destination) if destination is not None else None
        if destination is not None and other is None:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        target_node = guard_control(ax, root, *other, live) if other else None
        fields = (target_node.role, label_of(target_node)) if target_node else ()
        identity = ActionIdentity(bundle, approved.role, label_of(approved), fields)

        def check_window() -> None:
            require_not_protected(ax, root, bundle, self._home, self._data_dir)
            window = attribute(ax, root, "AXFocusedWindow")
            if window is None or self._keys.get(window) != focused_window_key(snapshot.root):
                raise DesktopError(DESKTOP_TARGET_CHANGED)

        def perform() -> None:
            owner = self._live_front(frontmost)
            require_not_max(owner, current)
            require_not_protected(ax, root, bundle, self._home, self._data_dir)
            node = approved
            if bring_forward_needed(owner.bundle_id, bundle, MAX_BUNDLE_IDS):
                self._bring_forward(apps, frontmost, owner, current)
                node = guard_control(ax, root, element, expected, live)
                front = self._live_front(frontmost)
                if front.pid != snapshot.pid or (node.role, label_of(node)) != (
                    approved.role,
                    label_of(approved),
                ):
                    raise DesktopError(DESKTOP_TARGET_CHANGED)
                require_not_protected(ax, root, bundle, self._home, self._data_dir)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            if extra:
                dispatch_extra(
                    ax,
                    cast(PointerEvents, events),
                    root,
                    snapshot.pid,
                    step,
                    partial(bound_endpoint, ax, root, check_window, live),
                    (element, expected, approved),
                    (*other, target_node) if other and target_node else None,
                )
            elif step.action == "click":
                click(ax, events, snapshot.pid, element, node)
            elif step.action == "scroll" and step.delta is not None:
                scroll(ax, events, snapshot.pid, element, node, step.delta)
            elif step.action == "select" and step.option is not None:
                select_option(ax, element, node, step.option, live)
            else:
                keyboard(ax, events, snapshot.pid, root, element, node, step)
            settle(ax, snapshot.pid)

        return PreparedControl(identity, perform)

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        """A menu or shortcut on the looked-at app, under the same input guards."""
        ax, events, _, apps, frontmost = self._interfaces()
        current = self._target_app(apps, frontmost, snapshot)
        bundle = self._bundle(current)
        require_not_max(self._live_front(frontmost), current)
        if app_refused(bundle):
            raise DesktopRefusal(PROTECTED_INPUT_DENIED, hard_denied(bundle))
        root = app_element(ax, snapshot.pid)
        guard_app_input(ax, root, live)

        def ready() -> None:
            guard_app_input(ax, root, live)
            require_not_protected(ax, root, bundle, self._home, self._data_dir)
            if not live():
                raise DesktopError(ACTION_STOPPED)

        def perform() -> None:
            owner = self._live_front(frontmost)
            require_not_max(owner, current)
            ready()
            if bring_forward_needed(owner.bundle_id, bundle, MAX_BUNDLE_IDS):
                self._bring_forward(apps, frontmost, owner, current)
                if self._live_front(frontmost).pid != snapshot.pid:
                    raise DesktopError(DESKTOP_TARGET_CHANGED)
            if step.action == "menu" and step.path is not None:
                choose_menu_item(ax, root, step.path, ready)
            elif step.action == "key_combo" and step.key is not None:
                ready()
                send_chord(events, snapshot.pid, step.key)
            else:
                raise DesktopError("This desktop step needs a reference.")
            settle(ax, snapshot.pid)

        return PreparedControl(whole_app_identity(bundle, step), perform)
