"""Which apps run, and how one is opened and brought to the front (task 323).

Pure decisions, so the launch and activation rules are unit-tested without a
Mac. The adapter in ``maxd.desktop.launch`` runs the commands they plan.

maxd runs in the background under MaxAgent, with no Cocoa run loop. There
``NSRunningApplication.activateWithOptions_`` is refused or ignored in most
tries on macOS 26 (task 314), and ``NSWorkspace.runningApplications`` goes
stale. So the running list comes from ``lsappinfo``, an app starts through
Launch Services (``/usr/bin/open``), and activation goes through
accessibility first (``AXFrontmost`` and ``AXRaise``), then Launch Services
again. Only the window server's front pid counts as a focus.

Ported from the owner's earlier project Dot (``dotagent/desktop/apps.py``).
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from maxd.desktop.app_id import NOT_AN_APP, is_app_identifier, is_bundle_id
from maxd.desktop.service import DesktopError

_HEADER = re.compile(r'^\s*\d+\)\s+"(?P<name>.*)"\s+ASN:', re.MULTILINE)
_BUNDLE_ID = re.compile(r'^\s*bundleID="(?P<value>[^"]*)"', re.MULTILINE)
_BUNDLE_PATH = re.compile(r'^\s*bundle path="(?P<value>[^"]*)"', re.MULTILINE)
_PID = re.compile(r"^\s*pid = (?P<pid>\d+)\b", re.MULTILINE)
#: Launch Services' procNotFound: the app is still quitting, so try again.
LAUNCH_SERVICES_BUSY = "-600"
#: Max's own app names. A name is refused before anything starts; the bundle
#: id of what a name started is checked again before it is activated.
MAX_APP_NAMES = frozenset({"max", "maxagent"})


@dataclass(frozen=True, slots=True)
class AppInfo:
    """One running app, as ``lsappinfo`` lists it."""

    pid: int
    #: The localized name the Mac shows ("Hesap Makinesi").
    name: str
    bundle_id: str | None
    #: The bundle's file name without ``.app`` ("Calculator"), which
    #: ``open -a`` also takes; empty when unknown.
    file_name: str


@dataclass(frozen=True, slots=True)
class OpenResult:
    """What one ``/usr/bin/open`` run returned."""

    returncode: int
    stderr: str


def parse_lsappinfo(text: str) -> tuple[AppInfo, ...]:
    """The apps in ``lsappinfo list`` output; one with no pid yet is still launching."""
    headers = list(_HEADER.finditer(text))
    apps: list[AppInfo] = []
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        block = text[header.end() : end]
        pid = _PID.search(block)
        if pid is None or int(pid["pid"]) <= 0:
            continue
        bundle = _BUNDLE_ID.search(block)
        path = _BUNDLE_PATH.search(block)
        apps.append(
            AppInfo(
                int(pid["pid"]),
                header["name"],
                bundle["value"] if bundle else None,
                _file_name(path["value"]) if path else "",
            )
        )
    return tuple(apps)


def _file_name(bundle_path: str) -> str:
    leaf = bundle_path.rstrip("/").rsplit("/", 1)[-1]
    return leaf[: -len(".app")] if leaf.casefold().endswith(".app") else leaf


def open_arguments(app: str) -> tuple[str, str]:
    """The arguments ``/usr/bin/open`` takes to start ``app``: ``-b`` or ``-a``."""
    if not is_app_identifier(app):
        raise DesktopError(NOT_AN_APP)
    return ("-b", app) if is_bundle_id(app) else ("-a", app)


def names_max(app: str) -> bool:
    """Whether a name, not a bundle ID, is one of Max's own apps."""
    return app.casefold() in MAX_APP_NAMES


def find_running(apps: Sequence[AppInfo], selector: str) -> AppInfo | None:
    """The one running app ``selector`` names by bundle ID, else by shown or file name.

    ``None`` when none runs. Several matches raise: Max acts on one app.
    """
    matches = [app for app in apps if app.bundle_id == selector]
    if not matches:
        wanted = selector.casefold()
        matches = [app for app in apps if wanted in (app.name.casefold(), app.file_name.casefold())]
    if len(matches) > 1:
        raise DesktopError("Choose one running Mac app by its bundle ID.")
    return matches[0] if matches else None


def wait_until(
    done: Callable[[], bool],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    timeout_s: float,
    interval_s: float,
) -> bool:
    """Whether ``done`` became true within ``timeout_s``; read at least once."""
    deadline = clock() + timeout_s
    while True:
        if done():
            return True
        if clock() >= deadline:
            return False
        sleep(interval_s)


def launch_with_retry(
    run_open: Callable[[], OpenResult],
    sleep: Callable[[float], None],
    attempts: int,
    delay_s: float,
) -> None:
    """Run ``open`` until it succeeds; only -600 (still quitting) is retried."""
    for attempt in range(1, attempts + 1):
        result = run_open()
        if result.returncode == 0:
            return
        if LAUNCH_SERVICES_BUSY not in result.stderr or attempt == attempts:
            break
        sleep(delay_s)
    raise DesktopError("The Mac app could not be opened.")


@dataclass(frozen=True, slots=True)
class Activation:
    """The effects one activation uses, all on the desktop worker."""

    #: The pid of the app in front right now, or ``None``.
    front_pid: Callable[[], int | None]
    #: Set ``AXFrontmost`` and raise the main window.
    raise_app: Callable[[], None]
    #: Open the app again through Launch Services.
    reopen: Callable[[], None]
    #: Wait up to the given seconds for a condition; see ``wait_until``.
    wait: Callable[[Callable[[], bool], float], bool]


def bring_to_front(pid: int, effects: Activation, settle_s: float) -> bool:
    """Bring the app with ``pid`` to the front; whether the window server shows it.

    Accessibility first, verified for half of ``settle_s``; then Launch
    Services, verified for ``settle_s``. Never ``activateWithOptions_``.
    """

    def in_front() -> bool:
        return effects.front_pid() == pid

    if in_front():
        return True
    effects.raise_app()
    if effects.wait(in_front, settle_s / 2):
        return True
    effects.reopen()
    return effects.wait(in_front, settle_s)
