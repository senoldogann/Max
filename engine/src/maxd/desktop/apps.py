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

An ``open`` selector is never launched as given: Launch Services resolves
bundle IDs case-insensitively and also takes app names, so the raw string
must not be what the refusals run on. The selector is first resolved to one
installed app bundle, and every refusal and the permission gate run on that
bundle's real ``CFBundleIdentifier``, case-folded, before anything starts.
Only the resolved path is launched.

Ported from the owner's earlier project Dot (``dotagent/desktop/apps.py``).
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from maxd.desktop.app_id import is_bundle_id
from maxd.desktop.protected import refused_app, refused_app_message
from maxd.desktop.service import MAX_BUNDLE_IDS, SELF_CONTROL_DENIED, DesktopError

_HEADER = re.compile(r'^\s*\d+\)\s+"(?P<name>.*)"\s+ASN:', re.MULTILINE)
_BUNDLE_ID = re.compile(r'^\s*bundleID="(?P<value>[^"]*)"', re.MULTILINE)
_BUNDLE_PATH = re.compile(r'^\s*bundle path="(?P<value>[^"]*)"', re.MULTILINE)
_PID = re.compile(r"^\s*pid = (?P<pid>\d+)\b", re.MULTILINE)
# lsappinfo may put state flags (!signalled, !cgsConnection) between the
# pid and the type; a Foreground app in that state is still regular.
_TYPE = re.compile(r'^\s*pid = \d+(?:\s+!\w+)*\s+type="(?P<value>[^"]*)"', re.MULTILINE)
#: Launch Services' procNotFound: the app is still quitting, so try again.
LAUNCH_SERVICES_BUSY = "-600"
#: Max's own app names. A name is refused before anything starts; the bundle
#: id of what a name resolves to is checked again before it is launched.
MAX_APP_NAMES = frozenset({"max", "maxagent"})
#: The only folders an app may be opened from, in preference order when
#: several copies of one bundle ID are installed. A copy elsewhere (a
#: DerivedData debug build, say) is refused, never launched. The two
#: Cryptex folders are where macOS 26 keeps Safari: ``/Applications/Safari.app``
#: is a symlink into the sealed Cryptex volume, and a bundle is judged by
#: the path it resolves to.
ALLOWED_APP_ROOTS = (
    "/Applications",
    "/System/Applications",
    "~/Applications",
    "/System/Cryptexes/App/System/Applications",
    "/System/Volumes/Preboot/Cryptexes/App/System/Applications",
)
#: Finder alone may be opened from CoreServices, by this exact path: the
#: rest of that folder is setup, erase and installer apps desktop control
#: must never launch (task 323 round 2).
FINDER_PATH = "/System/Library/CoreServices/Finder.app"
_MAX_FOLDED = frozenset(bundle.casefold() for bundle in MAX_BUNDLE_IDS)


@dataclass(frozen=True, slots=True)
class AppInfo:
    """One running app, as ``lsappinfo`` lists it."""

    pid: int
    #: The localized name the Mac shows ("Hesap Makinesi").
    name: str
    bundle_id: str | None
    #: The bundle's file name without ``.app`` ("Calculator"), which an
    #: app-name selector also takes; empty when unknown.
    file_name: str
    #: The bundle's path; empty when unknown.
    path: str
    #: Whether it is a regular (Foreground) app, not a background agent
    #: or a UI-element helper.
    regular: bool


@dataclass(frozen=True, slots=True)
class InstalledApp:
    """One installed app bundle a selector resolved to, not yet launched."""

    path: str
    #: The bundle's real ``CFBundleIdentifier``, as its Info.plist says.
    bundle_id: str
    name: str
    #: Whether it is a regular app (no LSUIElement / LSBackgroundOnly).
    regular: bool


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
        kind = _TYPE.search(block)
        apps.append(
            AppInfo(
                int(pid["pid"]),
                header["name"],
                bundle["value"] if bundle else None,
                _file_name(path["value"]) if path else "",
                path["value"] if path else "",
                kind is not None and kind["value"] == "Foreground",
            )
        )
    return tuple(apps)


def _file_name(bundle_path: str) -> str:
    leaf = bundle_path.rstrip("/").rsplit("/", 1)[-1]
    return leaf[: -len(".app")] if leaf.casefold().endswith(".app") else leaf


def same_bundle(one: str | None, other: str | None) -> bool:
    """Whether two bundle IDs name one app; Launch Services folds case."""
    return one is not None and other is not None and one.casefold() == other.casefold()


def names_max(app: str) -> bool:
    """Whether a name, not a bundle ID, is one of Max's own apps."""
    return app.casefold() in MAX_APP_NAMES


def refusal_message(bundle_id: str) -> str | None:
    """Why ``bundle_id`` may never be opened, or ``None`` when it may.

    Runs on the resolved bundle ID, case-folded: Max itself, the password
    managers, the screen saver and the other system agents.
    """
    folded = bundle_id.casefold()
    if folded in _MAX_FOLDED:
        return SELF_CONTROL_DENIED
    if refused_app(bundle_id):
        return refused_app_message(bundle_id)
    return None


def _root_parts(root: str, home: Path) -> tuple[str, ...]:
    expanded = home / "Applications" if root.startswith("~/") else Path(root)
    return tuple(part.casefold() for part in expanded.parts)


def _root_index(path: str, home: Path) -> int | None:
    """Which allowed root ``path`` sits under, or ``None`` when outside all.

    Finder at its exact CoreServices path counts as one past the last
    root, so preference order among roots never changes for it.
    """
    parts = tuple(part.casefold() for part in Path(path).parts)
    if ".." in parts:
        return None
    if parts == tuple(part.casefold() for part in Path(FINDER_PATH).parts):
        return len(ALLOWED_APP_ROOTS)
    for index, root in enumerate(ALLOWED_APP_ROOTS):
        root_parts = _root_parts(root, home)
        if len(parts) > len(root_parts) and parts[: len(root_parts)] == root_parts:
            return index
    return None


def allowed_root_name(path: str, home: Path) -> str | None:
    """The allowed root ``path`` sits in, for logs that never carry the path."""
    index = _root_index(path, home)
    if index is None:
        return None
    return FINDER_PATH if index == len(ALLOWED_APP_ROOTS) else ALLOWED_APP_ROOTS[index]


def in_allowed_roots(path: str, home: Path) -> bool:
    """Whether an app bundle at ``path`` may be opened from there."""
    return _root_index(path, home) is not None


def _preference(app: InstalledApp, home: Path) -> tuple[int, str]:
    index = _root_index(app.path, home)
    return (index if index is not None else len(ALLOWED_APP_ROOTS), app.path.casefold())


def choose_installed(selector: str, candidates: Sequence[InstalledApp], home: Path) -> InstalledApp:
    """The one installed app ``selector`` may open, or why none may.

    ``candidates`` is every installed copy the adapter found for the
    selector, by bundle ID or by name, case-insensitively. Only regular
    apps in the allowed folders are chosen; a refused bundle ID is refused
    however it was named and wherever its copy sits.
    """
    if not candidates:
        if is_bundle_id(selector):
            raise DesktopError(
                f"No installed Mac app has bundle ID or name {selector}. "
                "Check the bundle ID or the app's name."
            )
        raise DesktopError(
            f"No installed Mac app is named {selector!r}. "
            "Check the name, or open the app by its bundle ID."
        )
    allowed = [app for app in candidates if in_allowed_roots(app.path, home)]
    pool = allowed or list(candidates)
    # Every distinct ID in the pool, unconditionally: a name matching a
    # refused app and a regular one must refuse, never drop the refused
    # copy in the regular filter and open it (task 323 round 2).
    seen: set[str] = set()
    for app in pool:
        if app.bundle_id.casefold() in seen:
            continue
        seen.add(app.bundle_id.casefold())
        if (refusal := refusal_message(app.bundle_id)) is not None:
            raise DesktopError(refusal)
    regular = [app for app in pool if app.regular]
    if not regular:
        raise DesktopError(
            f"{selector!r} is not a regular Mac app; it runs in the background, "
            "so it cannot be opened."
        )
    by_folded: dict[str, str] = {}
    for app in regular:
        by_folded.setdefault(app.bundle_id.casefold(), app.bundle_id)
    distinct = sorted(by_folded.values(), key=str.casefold)
    if len(distinct) > 1:
        raise DesktopError(
            f"More than one Mac app matches {selector!r}: {', '.join(distinct)}. "
            "Use the bundle ID of the one you mean."
        )
    chosen = min(regular, key=lambda app: _preference(app, home))
    if not in_allowed_roots(chosen.path, home):
        raise DesktopError(
            f"{chosen.bundle_id} was found at {chosen.path}, outside the folders "
            f"Max may open apps from ({', '.join(ALLOWED_APP_ROOTS)}; Finder alone "
            f"at {FINDER_PATH}), so it was not opened."
        )
    return chosen


def launch_arguments(path: str, background: bool) -> tuple[str, ...]:
    """The arguments ``/usr/bin/open`` takes to start the bundle at ``path``.

    The exact resolved path, never a bundle ID or name Launch Services
    would resolve again, and never a document or URL. A fresh launch goes
    in the background (``-g``) so the owner's front app stays until the
    checked activation; a reopen brings the app forward.
    """
    if not path.startswith("/") or not path.casefold().endswith(".app"):
        raise DesktopError("This Mac app could not be opened.")
    return ("-g", path) if background else (path,)


def find_running(apps: Sequence[AppInfo], selector: str) -> AppInfo | None:
    """The one running app ``selector`` names by bundle ID, else by shown or file name.

    Bundle IDs compare case-folded, as Launch Services resolves them.
    A name only matches a regular app, never a background agent or a
    UI-element helper. ``None`` when none runs; several matches raise:
    Max acts on one app.
    """
    matches = [app for app in apps if same_bundle(app.bundle_id, selector)]
    if not matches:
        wanted = selector.casefold()
        matches = [
            app
            for app in apps
            if app.regular and wanted in (app.name.casefold(), app.file_name.casefold())
        ]
    if len(matches) > 1:
        raise DesktopError("Choose one running Mac app by its bundle ID.")
    return matches[0] if matches else None


def is_running(apps: Sequence[AppInfo], pid: int) -> bool:
    """Whether ``pid`` is still in the running list."""
    return any(app.pid == pid for app in apps)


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
    #: Open the app again through Launch Services; ``False`` when that
    #: must not happen (the app is no longer running), so the activation
    #: fails at once instead of relaunching it.
    reopen: Callable[[], bool]
    #: Wait up to the given seconds for a condition; see ``wait_until``.
    wait: Callable[[Callable[[], bool], float], bool]
    #: Whether the app is frontmost by accessibility while it has no
    #: on-screen window, so the window server cannot show it in front
    #: (Finder with no windows, an app still opening its first window).
    windowless_front: Callable[[], bool]


def bring_to_front(pid: int, effects: Activation, settle_s: float) -> bool:
    """Bring the app with ``pid`` to the front; whether the window server shows it.

    Accessibility first, verified for half of ``settle_s``; then Launch
    Services, verified for ``settle_s``. Never ``activateWithOptions_``.
    An app with no on-screen window counts by its ``AXFrontmost`` alone.
    """

    def in_front() -> bool:
        return effects.front_pid() == pid or effects.windowless_front()

    if in_front():
        return True
    effects.raise_app()
    if effects.wait(in_front, settle_s / 2):
        return True
    if not effects.reopen():
        return False
    return effects.wait(in_front, settle_s)
