"""Lazy PyObjC driver. All methods run on the desktop worker."""

import logging
import re
import sys
import time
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
    in_allowed_roots,
    is_running,
    names_max,
    refusal_message,
    same_bundle,
    system_refused,
)
from maxd.desktop.ax import AX, Walk, app_element, attribute, read_node, set_timeout
from maxd.desktop.focus import (
    bring_forward_needed,
    max_pids,
    plan_focus,
    restore_needed,
    targets_max,
)
from maxd.desktop.front import FrontmostApp, RunningAppClass, WindowList
from maxd.desktop.input import Step
from maxd.desktop.launch import (
    Apps,
    Front,
    LaunchServices,
    WorkspaceClass,
    activate,
    give_focus_back,
    still_running,
    wait_running,
)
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

_LOG = logging.getLogger(__name__)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{1,199}\Z")
#: How long a focus step waits for the target to really be in front, and how
#: often it looks. Activation is asynchronous and macOS may decline it.
FOCUS_SETTLE_SECONDS = 1.0
#: How long an open step's app may take to come to the front once it runs.
OPEN_SETTLE_SECONDS = 5.0
_MODAL_ROLES = frozenset({"AXSheet", "AXDialog"})
_MODAL_SUBROLES = frozenset({"AXDialog", "AXSystemDialog", "AXFloatingWindow"})
_NOT_RUNNING = "This Mac app is not running. Open it with an open step first."


class MacDriver:
    def __init__(self, data_dir: Path) -> None:
        # The loaded settings' data dir (MAX_DATA_DIR already applied).
        self._data_dir = data_dir
        self._home = Path.home()
        self._native: tuple[AX, Events, DisplayAPI, Apps, Front] | None = None
        self._timeout_ready = False
        self._pid = 0
        self._elements: dict[int, tuple[object, AxNode]] = {}
        self._keys: dict[object, int] = {}
        self._next_key = 1
        # The app the owner had in front, and the app this driver
        # activated, while a focus step's batch runs (task 138).
        self._restore_to: tuple[AppInfo, str] | None = None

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
        if not bundle or not _ID.fullmatch(bundle) or system_refused(bundle):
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
            raise DesktopError(SELF_CONTROL_DENIED)
        if is_bundle_id(app) and (refusal := refusal_message(app)) is not None:
            # A refused ID is refused even when no copy is installed, so
            # the answer stays "do not retry", never "not installed".
            raise DesktopError(refusal)
        return choose_installed(app, apps.installed(app), self._home)

    def resolve_open(self, app: str) -> str:
        """The bundle ID an open step resolves to, before the gate (task 323)."""
        _, _, _, apps, _ = self._interfaces()
        return self._resolve(apps, app).bundle_id

    def read(self, app: str | None) -> Snapshot:
        ax, _, _, apps, frontmost = self._interfaces()
        running = self._find(apps, frontmost, app)
        pid, bundle = running.pid, self._bundle(running)
        if app is not None and not same_bundle(bundle, app):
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

    def _live_front(self, frontmost: Front) -> AppInfo:
        """The live front app; fails closed when none can be read."""
        front = frontmost.frontmost_app()
        if front is None:
            raise DesktopError("There is no front Mac app.")
        return front

    def _require_not_max(self, front: AppInfo | None, target: AppInfo) -> None:
        """Hard-deny input whose target is Max itself, by bundle id and by pid.

        The pid check uses the live front app: when Max is in front, its pid
        is refused whatever bundle id the target reports. Max being in front
        is no reason to refuse otherwise: input is pid-targeted, and the
        target is brought forward first (task 208).
        """
        fronts = [] if front is None else [(front.bundle_id, front.pid)]
        pids = max_pids(fronts, MAX_BUNDLE_IDS)
        if targets_max(target.bundle_id, target.pid, MAX_BUNDLE_IDS, pids):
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

    def _bring_forward(self, apps: Apps, frontmost: Front, owner: AppInfo, target: AppInfo) -> None:
        """Bring the target forward while Max is in front; Max comes back after the batch."""
        bundle = self._bundle(target)
        # Keep the first app the owner had in front across a batch's steps, and
        # remember it before waiting, so a late activation still gives focus back.
        if self._restore_to is None:
            self._restore_to = (owner, bundle)
        if not activate(apps, frontmost, target, FOCUS_SETTLE_SECONDS, time.monotonic, time.sleep):
            raise DesktopError(f"{bundle} could not be brought forward. Try again.")

    def _bring_in(
        self, apps: Apps, frontmost: Front, front: AppInfo | None, target: AppInfo, settle_s: float
    ) -> str:
        """Activate a focus or open step's app and remember the owner's; its bundle."""
        bundle = self._bundle(target)
        if app_refused(bundle):
            raise DesktopError(PROTECTED_INPUT_DENIED)
        self._require_not_max(front, target)
        plan = plan_focus("focus", bundle, front.bundle_id if front else None)
        if not activate(apps, frontmost, target, settle_s, time.monotonic, time.sleep):
            raise DesktopError(f"{bundle} could not be brought forward. Look again before acting.")
        # Only remember the owner's app when this step really moved focus.
        moved = front is not None and plan.restore_to is not None
        self._restore_to = (front, bundle) if moved and front is not None else None
        return bundle

    def focus(self, app: str) -> str:
        if app_refused(app):
            raise DesktopError(PROTECTED_INPUT_DENIED)
        _, _, _, apps, frontmost = self._interfaces()
        if any(same_bundle(app, bundle) for bundle in MAX_BUNDLE_IDS):
            raise DesktopError(SELF_CONTROL_DENIED)
        front = self._live_front(frontmost)
        running = self._find(apps, frontmost, app)
        if not same_bundle(app, self._bundle(running)):
            raise DesktopError("Focus a running Mac app by its bundle ID.")
        return self._bring_in(apps, frontmost, front, running, FOCUS_SETTLE_SECONDS)

    def open(self, app: str) -> str:
        """Launch ``app`` (a bundle ID or name) when it is not running, and activate it.

        The selector resolves to one installed bundle first; the refusals
        run on its real bundle ID, and only its exact path is launched, in
        the background, before the checked activation. The owner's front
        app is recorded first and given back on every failure after that.
        """
        _, _, _, apps, frontmost = self._interfaces()
        resolved = self._resolve(apps, app)
        owner = frontmost.frontmost_app()
        try:
            running = find_running(apps.running(), resolved.bundle_id)
            if (
                running is not None
                and running.path
                and not in_allowed_roots(running.path, self._home)
            ):
                # A running debug build is not the installed app.
                raise DesktopError(
                    f"{resolved.bundle_id} is running from {running.path}, outside "
                    "the folders Max may open apps from, so it was not opened."
                )
            if running is None:
                apps.launch(resolved.path, True)
                running = wait_running(apps, resolved.bundle_id, time.monotonic, time.sleep)
                if not still_running(apps, running.pid):
                    raise DesktopError(
                        f"{resolved.bundle_id} quit right after starting. Try again."
                    )
            return self._bring_in(apps, frontmost, owner, running, OPEN_SETTLE_SECONDS)
        except DesktopError as error:
            note = give_focus_back(
                apps,
                frontmost,
                owner,
                resolved.bundle_id,
                FOCUS_SETTLE_SECONDS,
                time.monotonic,
                time.sleep,
            )
            if note is None:
                raise
            raise DesktopError(f"{error}{note}") from None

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
        _, _, _, apps, frontmost = self._interfaces()
        front = frontmost.frontmost_app()
        if not restore_needed(owner.bundle_id, activated, front.bundle_id if front else None):
            return None
        bundle = owner.bundle_id
        if not bundle:
            return None
        if not is_running(apps.running(), owner.pid):
            # Never relaunch the owner's app during a restore.
            _LOG.warning(
                "desktop_restore_skipped",
                extra={"pid": owner.pid, "bundle_id": bundle, "reason": "not_running"},
            )
            raise DesktopError(
                "The Mac app the owner had in front is no longer running, so it was left closed."
            )
        if not activate(apps, frontmost, owner, FOCUS_SETTLE_SECONDS, time.monotonic, time.sleep):
            _LOG.warning("desktop_restore_failed", extra={"pid": owner.pid, "bundle_id": bundle})
            raise DesktopError("The Mac app the owner had in front could not be brought back.")
        return bundle

    def _target_app(self, apps: Apps, frontmost: Front, snapshot: Snapshot) -> AppInfo:
        """The snapshot's app, still running under the same pid."""
        try:
            running = self._find(apps, frontmost, snapshot.app)
        except DesktopError:
            raise DesktopError(DESKTOP_TARGET_CHANGED) from None
        if running.pid != snapshot.pid or self._pid != snapshot.pid:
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
        ax, events, _, apps, frontmost = self._interfaces()
        # Max may not drive itself. The target app may sit behind other
        # windows, because AX actions and pid-targeted events reach
        # background apps (task 138); only Max in front brings it forward.
        front = self._live_front(frontmost)
        current = self._target_app(apps, frontmost, snapshot)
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
            if bring_forward_needed(owner.bundle_id, bundle, MAX_BUNDLE_IDS):
                self._bring_forward(apps, frontmost, owner, current)
            if step.action == "click":
                click(ax, events, snapshot.pid, element, node)
            elif step.action == "scroll" and step.delta is not None:
                scroll(ax, events, snapshot.pid, element, node, step.delta)
            else:
                keyboard(ax, events, snapshot.pid, root, element, node, step)

        return PreparedControl(ActionIdentity(bundle, node.role, label_of(node), ()), perform)
