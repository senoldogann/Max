"""A fake Mac for MacDriver tests: lsappinfo, Launch Services, AX raise and the window server.

One object plays both of the driver's app interfaces (``Apps`` and
``Front``). An accepted activation shows up in the window server only after
``lag`` reads, as macOS activates asynchronously.
"""

from dataclasses import dataclass, field

from maxd.desktop.apps import AppInfo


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
    #: Every AX raise and Launch Services open aimed at this app.
    activated: int = 0

    def info(self) -> AppInfo:
        return AppInfo(self.pid, self.name or self.bundle, self.bundle, self.file_name)


@dataclass
class FakeMac:
    running_apps: list[FakeApp]
    front: FakeApp | None
    #: Apps Launch Services can start, by bundle ID and by name.
    installed: list[FakeApp] = field(default_factory=list[FakeApp])
    lag: int = 0
    launches: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    list_reads: int = 0
    _pending: FakeApp | None = None
    _reads_left: int = 0

    def _show(self, app: FakeApp) -> None:
        self._pending, self._reads_left = app, self.lag

    def _read(self) -> FakeApp | None:
        if self._pending is not None:
            if self._reads_left == 0:
                self.front, self._pending = self._pending, None
            else:
                self._reads_left -= 1
        return self.front

    # Apps
    def running(self) -> list[AppInfo]:
        self.list_reads += 1
        return [app.info() for app in self.running_apps]

    def launch(self, arguments: tuple[str, str]) -> None:
        self.launches.append(arguments)
        flag, wanted = arguments
        for app in [*self.running_apps, *self.installed]:
            names = {app.bundle} if flag == "-b" else {app.name or app.bundle, app.file_name}
            if wanted.casefold() not in {name.casefold() for name in names}:
                continue
            if app not in self.running_apps:
                self.running_apps.append(app)
            app.activated += 1
            if app.reopens:
                self._show(app)
            return

    def raise_app(self, pid: int) -> None:
        for app in self.running_apps:
            if app.pid == pid:
                app.activated += 1
                if app.raises:
                    self._show(app)

    # Front
    def front_pid(self) -> int | None:
        front = self._read()
        return front.pid if front is not None else None

    def frontmost_app(self) -> AppInfo | None:
        front = self._read()
        return front.info() if front is not None else None


class NoWindowAX:
    """Fake AX: the target has no focused window (task 226)."""

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, options: object
    ) -> tuple[int, None]:
        return -25212, None  # kAXErrorNoValue
