"""Protected files and apps native desktop input must never reach (task 226).

Pure path rules, no I/O beyond canonicalizing the paths handed in: the Mac
driver reads the target window's ``AXDocument`` right before native input
and asks here whether that document may receive it. In ``full_auto`` a
document in Max's data dir (``IDENTITY.md``, ``SOUL.md``, ``MEMORY.md``) would
otherwise be edited through TextEdit, skipping the hard Ask, and the same path
reaches ``~/.ssh``, the Keychains and browser profiles.

Only one direction counts: the document is a protected root or under
one. A folder that merely contains a protected root -- the home folder,
``~/Library/Application Support``, ``/`` -- stays usable, or a Finder
window there would refuse all input in the places the owner goes most.
(The two-way check in OpenBot's ``forbidden_paths_with_home``,
``desktop/src-tauri/src/host_access.rs``, MIT, is for granting folder
access, which this is not.)
"""

from pathlib import Path
from urllib.parse import unquote, urlparse

#: Apps native input into is always refused, whatever document they show
#: (docs/vault.md): Keychain Access, and the Passwords app on macOS 15+.
PROTECTED_APP_BUNDLE_IDS = frozenset({"com.apple.keychainaccess", "com.apple.Passwords"})
#: System apps desktop control never reaches, whatever they show: the
#: login, authorization and screen-saver agents and the menu-bar system
#: apps (task 323).
SYSTEM_REFUSED_BUNDLE_IDS = frozenset(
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
#: The one set of bundle IDs desktop control refuses outright, named once
#: for the driver and the approval gate's hard denies (task 323 round 2):
#: the password managers and the system agents. Max itself is separate
#: (``maxd.desktop.service.MAX_BUNDLE_IDS``) with its own message.
REFUSED_APP_BUNDLE_IDS = PROTECTED_APP_BUNDLE_IDS | SYSTEM_REFUSED_BUNDLE_IDS
#: The fixed refusal the model sees. It never echoes the document path or
#: the text that would have been typed.
PROTECTED_INPUT_DENIED = (
    "Max cannot use desktop input in a protected file, folder or app. "
    "Do not retry this or an equivalent action."
)

#: Browser profile folders under ``~/Library/Application Support``.
_BROWSER_PROFILES = (
    "Google/Chrome",
    "Google/Chrome Beta",
    "Google/Chrome Canary",
    "Chromium",
    "BraveSoftware/Brave-Browser",
    "Microsoft Edge",
    "Vivaldi",
    "Arc/User Data",
    "com.operasoftware.Opera",
    "Firefox",
    "Waterfox",
    "Zen",
)


_PROTECTED_FOLDED = frozenset(bundle.casefold() for bundle in PROTECTED_APP_BUNDLE_IDS)
_SYSTEM_FOLDED = frozenset(bundle.casefold() for bundle in SYSTEM_REFUSED_BUNDLE_IDS)
_REFUSED_FOLDED = frozenset(bundle.casefold() for bundle in REFUSED_APP_BUNDLE_IDS)


def app_refused(bundle_id: str | None) -> bool:
    """Whether native input into this app is refused whatever it shows.

    Case-folded: Launch Services resolves bundle IDs case-insensitively,
    so ``com.apple.passwords`` is the Passwords app (task 323).
    """
    return bundle_id is not None and bundle_id.casefold() in _PROTECTED_FOLDED


def system_refused(bundle_id: str | None) -> bool:
    """Whether ``bundle_id`` is one of the refused system agents."""
    return bundle_id is not None and bundle_id.casefold() in _SYSTEM_FOLDED


def refused_app(bundle_id: str | None) -> bool:
    """Whether desktop control refuses ``bundle_id`` outright, case-folded."""
    return bundle_id is not None and bundle_id.casefold() in _REFUSED_FOLDED


def refused_app_message(bundle_id: str) -> str:
    """The hard refusal for a refused app, for an open as well as a click or type.

    One text for the driver and the approval gate's hard deny (task 323).
    """
    return (
        f"{bundle_id} is a refused app and cannot be controlled. "
        "Do not retry this or an equivalent action."
    )


def input_refused(
    bundle_id: str | None, document: object, home: Path, data_dir: Path, *, tainted: bool = False
) -> bool:
    """Whether native input into this app showing this document is refused.

    No document -- a menu bar extra, the Dock, another windowless target
    -- is allowed here: there is no document to protect, and the
    app-level refusal has already run.
    """
    return app_refused(bundle_id) or document_refused(
        document, home=home, data_dir=data_dir, tainted=tainted
    )


def protected_roots(home: Path, data_dir: Path) -> tuple[Path, ...]:
    """Every folder native input must not reach, canonicalized.

    The default data dir stays protected beside a ``MAX_DATA_DIR``
    override: an old install's ``SOUL.md`` there is still the owner's.
    Max's Chrome profile sits inside the data dir; it is named anyway so
    the list reads as the task states it.
    """
    support = home / "Library" / "Application Support"
    roots = [
        data_dir,
        data_dir / "chrome-profile",
        support / "Max",
        support / "Max" / "chrome-profile",
        home / ".ssh",
        home / "Library" / "Keychains",
        home / ".gnupg",
        home / "Library" / "Safari",
        Path("/System"),
    ]
    roots.extend(support / profile for profile in _BROWSER_PROFILES)
    return tuple(_canonical(root) for root in roots)


def document_refused(
    document: object, *, home: Path, data_dir: Path, tainted: bool = False
) -> bool:
    """Whether the window's ``AXDocument`` is a protected local file.

    A non-file document (a web page, an untitled document, no document at
    all) has no local path to protect and is not refused here; a file on
    another host cannot be canonicalized and is refused.
    """
    path = _document_path(document)
    if path is None:
        return False
    if isinstance(path, _Remote):
        return True
    target = _canonical(path)
    roots = protected_roots(home, data_dir)
    if tainted:
        startup = (
            ".zshrc",
            ".zprofile",
            ".bash_profile",
            ".bashrc",
            ".profile",
            "Library/LaunchAgents",
        )
        roots += tuple(_canonical(home / entry) for entry in startup)
        roots += (_canonical(Path("/Library/LaunchAgents")),)
    return any(_contains(root, target) for root in roots)


class _Remote:
    """Sentinel: a file document whose host is not this Mac."""


_REMOTE = _Remote()


def _document_path(document: object) -> Path | _Remote | None:
    if not isinstance(document, str) or not document.strip():
        return None
    text = document.strip()
    parsed = urlparse(text)
    if parsed.scheme == "file":
        if parsed.netloc not in ("", "localhost"):
            return _REMOTE
        return Path(unquote(parsed.path)) if parsed.path else None
    if parsed.scheme:
        return None
    if text.startswith(("/", "~/")) or text == "~":
        return Path(text).expanduser()
    return None


def _canonical(path: Path) -> Path:
    """Resolve symlinks and ``..`` as far as the filesystem allows."""
    return path.expanduser().resolve(strict=False)


def _contains(root: Path, target: Path) -> bool:
    """Whether ``target`` is ``root`` or under it, part by part.

    Case-folded: the owner's volume is normally case-insensitive, so
    ``~/.SSH`` is ``~/.ssh`` there and must not slip past.
    """
    root_parts = tuple(part.casefold() for part in root.parts)
    target_parts = tuple(part.casefold() for part in target.parts)
    return target_parts[: len(root_parts)] == root_parts
