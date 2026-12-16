"""A fake Mac for MacDriver tests: lsappinfo, Launch Services, AX raise and the window server.

One object plays both of the driver's app interfaces (``Apps`` and
``Front``). An accepted activation shows up in the window server only after
``lag`` reads, as macOS activates asynchronously.

Like Launch Services, resolution is case-insensitive and by name, several
installed copies of one bundle ID can sit at different paths, and a
launched app can fail to appear, crash after appearing, steal focus while
starting, or refuse activation (task 323).
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from maxd.desktop.app_id import is_bundle_id
from maxd.desktop.apps import AppInfo, InstalledApp
from maxd.desktop.service import DesktopError


@dataclass
class FakeApp:
    bundle: str
    pid: int
    #: Whether AXFrontmost plus AXRaise brings it forward.
    raises: bool = True
    #: Whether opening it again through Launch Services brings it forward.
    reopens: bool = True
    name: str = ""
    file_name: str = ""
    #: Where this copy is installed; empty means /Applications/<name>.app.
    path: str = ""
    #: A regular app, not a background agent or UI-element helper.
    regular: bool = True
    #: Whether a launch ever lists it as running.
    appears: bool = True
    #: Whether it quits right after first appearing in the running list.
    crashes: bool = False
    #: Whether ``open`` itself fails for this copy.
    launch_fails: bool = False
    #: Whether starting it takes the front, even in the background.
    steals_focus: bool = False
    #: Whether it shows no on-screen window, so only AXFrontmost can tell
    #: that it is in front (Finder with no windows).
    windowless: bool = False
    #: Every AX raise and Launch Services open aimed at this app.
    activated: int = 0
    appeared_once: bool = field(default=False, repr=False)

    @property
    def bundle_path(self) -> str:
        leaf = self.file_name or self.name or self.bundle
        return self.path or f"/Applications/{leaf}.app"

    def info(self) -> AppInfo:
        return AppInfo(
            self.pid,
            self.name or self.bundle,
            self.bundle,
            self.file_name,
            self.bundle_path,
            self.regular,
        )

    def installed(self) -> InstalledApp:
        return InstalledApp(self.bundle_path, self.bundle, self.name or self.bundle, self.regular)

    def matches_name(self, wanted: str) -> bool:
        names = {self.name or self.bundle, self.file_name, self.bundle_path.rsplit("/", 1)[-1][:-4]}
        return wanted.casefold() in {name.casefold() for name in names if name}


@dataclass
class FakeMac:
    running_apps: list[FakeApp]
    front: FakeApp | None
    #: Apps Launch Services can start, by bundle ID and by name. Several
    #: copies of one bundle ID may sit at different paths.
    installed_apps: list[FakeApp] = field(default_factory=list[FakeApp])
    lag: int = 0
    #: Every launch, as (background, path) of the exact bundle opened.
    launches: list[tuple[bool, str]] = field(default_factory=list[tuple[bool, str]])
    list_reads: int = 0
    #: The app accessibility reports as frontmost when it has no window.
    ax_front: FakeApp | None = None
    #: Every sleep an open's polls asked for.
    sleeps: list[float] = field(default_factory=list[float])
    _pending: FakeApp | None = None
    _reads_left: int = 0

    def _show(self, app: FakeApp) -> None:
        if app.windowless:
            # No window to put in front: the window server keeps the old one.
            self.ax_front = app
            return
        self._pending, self._reads_left = app, self.lag

    def _read(self) -> FakeApp | None:
        if self._pending is not None:
            if self._reads_left == 0:
                self.front, self._pending = self._pending, None
            else:
                self._reads_left -= 1
        return self.front

    def _known(self) -> list[FakeApp]:
        """Installed copies plus running ones, each object once."""
        known = list(self.installed_apps)
        known.extend(app for app in self.running_apps if app not in known)
        return known

    # Apps
    def running(self) -> list[AppInfo]:
        self.list_reads += 1
        # A crashing app is listed once, then gone: the liveness check
        # after the launch is what catches it.
        crashed = [app for app in self.running_apps if app.crashes and app.appeared_once]
        for app in crashed:
            self.running_apps.remove(app)
        for app in self.running_apps:
            app.appeared_once = True
        return [app.info() for app in self.running_apps]

    def installed(self, selector: str) -> list[InstalledApp]:
        """Resolve like Launch Services: case-insensitive, by ID or name."""
        found: list[FakeApp] = []
        if is_bundle_id(selector):
            found = [app for app in self._known() if app.bundle.casefold() == selector.casefold()]
        if not found:
            found = [app for app in self._known() if app.matches_name(selector)]
        return [app.installed() for app in found]

    def launch(
        self, path: str, background: bool, bundle_id: str, sleep: Callable[[float], None]
    ) -> None:
        self.launches.append((background, path))
        for app in self._known():
            if app.bundle_path != path:
                continue
            if app.launch_fails:
                if app.steals_focus:
                    self.front = app
                raise DesktopError("The Mac app could not be opened.")
            if app not in self.running_apps and app.appears:
                self.running_apps.append(app)
            app.activated += 1
            if app.steals_focus or (not background and app.reopens):
                self._show(app)
            return
        raise DesktopError("The Mac app could not be opened.")

    def raise_app(self, pid: int) -> None:
        for app in self.running_apps:
            if app.pid == pid:
                app.activated += 1
                if app.raises:
                    self._show(app)

    def ax_frontmost(self, pid: int) -> bool:
        return self.ax_front is not None and self.ax_front.pid == pid

    def switch_front(self, app: FakeApp) -> None:
        """The owner brings ``app`` forward themselves, at once."""
        self.front, self._pending = app, None

    # Front
    def front_pid(self) -> int | None:
        front = self._read()
        return front.pid if front is not None else None

    def frontmost_app(self) -> AppInfo | None:
        front = self._read()
        return front.info() if front is not None else None

    def has_window(self, pid: int) -> bool:
        return not any(app.pid == pid and app.windowless for app in self.running_apps)

    #: Front window per pid for the background driver; a default frame
    #: unless a test sets ``window_frames[pid]`` (``None``: no window).
    window_frames: dict[int, tuple[int, tuple[float, float, float, float]] | None] = field(
        default_factory=dict
    )

    def window_frame(self, pid: int) -> tuple[int, tuple[float, float, float, float]] | None:
        if pid in self.window_frames:
            return self.window_frames[pid]
        return 1000 + pid, (0.0, 0.0, 800.0, 600.0)


class NoWindowAX:
    """Fake AX: the target has no focused window (task 226)."""

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, options: object
    ) -> tuple[int, None]:
        return -25212, None  # kAXErrorNoValue


class FakeEvents:
    """Quartz events, recorded: pid posts, HID posts, pointer warps."""

    kCGMouseButtonLeft = 0
    kCGEventLeftMouseDown = 1
    kCGEventLeftMouseUp = 2
    kCGScrollEventUnitPixel = 0
    kCGHIDEventTap = 0
    kCGEventSourceStateHIDSystemState = 1
    kCGAnyInputEventType = 0xFFFFFFFF

    def __init__(self) -> None:
        self.pid_posts: list[tuple[int, object]] = []
        self.hid_posts: list[object] = []
        self.warps: list[tuple[float, float]] = []
        self.location: tuple[float, float] = (10.0, 20.0)
        self.idle: float | None = 0.0

    def CGEventCreateKeyboardEvent(self, source: None, keycode: int, down: bool) -> object:
        return ("key", keycode, down)

    def CGEventSetFlags(self, event: object, flags: int) -> None:
        return None

    def CGEventKeyboardSetUnicodeString(self, event: object, size: int, text: str) -> None:
        return None

    def CGEventCreateMouseEvent(
        self, source: None, kind: int, point: tuple[float, float], button: int
    ) -> object:
        return ("mouse", kind, point, button)

    def CGEventCreateScrollWheelEvent(
        self, source: None, unit: int, count: int, delta: int
    ) -> object:
        return ("scroll", unit, count, delta)

    def CGEventSetLocation(self, event: object, point: tuple[float, float]) -> None:
        return None

    kCGEventSourceUserData = 42

    def CGEventSetIntegerValueField(self, event: object, field: int, value: int) -> None:
        assert field == self.kCGEventSourceUserData

    def CGEventPostToPid(self, pid: int, event: object) -> None:
        self.pid_posts.append((pid, event))

    def CGEventPost(self, tap: int, event: object) -> None:
        assert tap == self.kCGHIDEventTap
        self.hid_posts.append(event)

    def CGEventCreate(self, source: None) -> object:
        return ("location",)

    def CGEventGetLocation(self, event: object) -> tuple[float, float]:
        return self.location

    def CGWarpMouseCursorPosition(self, point: tuple[float, float]) -> int:
        self.warps.append(point)
        self.location = point
        return 0

    def CGEventSourceSecondsSinceLastEventType(self, state: int, event_type: int) -> float:
        if self.idle is None:
            raise RuntimeError("no idle clock")
        return self.idle
