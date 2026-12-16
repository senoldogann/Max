"""Signing in to sites for Max: an ordinary Chrome window on Max's profile.

Sites such as Google refuse sign-ins in browsers that report being
automated, so the owner signs in in a plain Chrome window — no
Playwright, no automation switches — and the runs' session then uses
that sign-in. That only works when the window and the session encrypt
cookies with the same keychain, so the window is started with the
switches the profile's marker calls for (see ``profile/keychain.py``).

Ported from Dot's ``browser/login.py`` (c72dfdb3e): the window runs in
a session of its own, so it stays open while the engine stops or
restarts, and what Chrome writes goes nowhere.
"""

import subprocess
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlsplit

from maxd.browser.profile.errors import CookieImportError, MaxProfileHeldError
from maxd.browser.profile.holder import profile_holder_pid
from maxd.browser.profile.import_cookies import ensure_max_profile
from maxd.browser.profile.keychain import (
    KeychainMode,
    keychain_switches,
    marker_path,
    read_keychain_mode,
    write_keychain_mode,
)
from maxd.browser.profile.preferences import (
    HIDE_CRASH_BUBBLE,
    keep_session_cookies,
    turn_off_chrome_saving,
)

#: The branded Chrome the sign-in window opens, as installed on macOS.
CHROME_BINARY = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class SignInWindowError(Exception):
    """A sign-in window failure with a stable machine-readable code."""

    code: ClassVar[str] = "sign_in_window_error"


class ChromeNotInstalledError(SignInWindowError):
    """The branded Chrome binary is not where macOS installs it."""

    code: ClassVar[str] = "chrome_not_installed"


class InvalidSignInURLError(SignInWindowError):
    """The address to open is not an http or https URL."""

    code: ClassVar[str] = "invalid_sign_in_url"


def validate_sign_in_url(url: str | None) -> str | None:
    """``url`` when it is an http(s) address a sign-in page can live at.

    Anything else — a ``file:`` path, a ``chrome:`` page, a bare word
    Chrome would read as a switch or a search — is refused before it
    reaches the command line.
    """
    if url is None:
        return None
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise InvalidSignInURLError(f"{url!r} is not an http or https address")
    return url


def sign_in_argv(
    user_data_dir: Path,
    url: str | None,
    mode: KeychainMode,
    *,
    binary: Path = CHROME_BINARY,
) -> list[str]:
    """The command line that opens ``user_data_dir`` in an ordinary window.

    A pure function: the profile, no first-run or default-browser
    prompts, the keychain switches of ``mode``, and the address when
    one is given. No automation switch is ever added — that is the
    point of the window.
    """
    argv = [
        str(binary),
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        HIDE_CRASH_BUBBLE,
        *keychain_switches(mode),
    ]
    checked = validate_sign_in_url(url)
    if checked is not None:
        argv.append(checked)
    return argv


def _ready_profile(user_data_dir: Path, binary: Path) -> KeychainMode:
    """The profile's keychain mode, once Chrome is there and nothing holds it.

    A missing marker is written with the mode branded Chrome infers
    (``system``), so the sign-ins this window saves are read back with
    the key they were written with even if the channel later changes.
    """
    if not binary.exists():
        raise ChromeNotInstalledError(f"Google Chrome is not installed at {binary}")
    try:
        holder = profile_holder_pid(user_data_dir)
    except CookieImportError as error:
        raise MaxProfileHeldError(
            f"Max's browser profile may be open: {error}; quit that Chrome window and retry"
        ) from error
    if holder is not None:
        raise MaxProfileHeldError(
            f"Max's browser profile is open in another Chrome (pid {holder}); "
            "quit that window before opening a sign-in window"
        )
    ensure_max_profile(user_data_dir)
    # Keep the session cookies already in the profile (imported or
    # signed in earlier) across this window's start.
    keep_session_cookies(user_data_dir, create=False)
    # The owner types passwords here; Chrome must not keep them (vault.md).
    turn_off_chrome_saving(user_data_dir)
    mode = read_keychain_mode(user_data_dir, "chrome")
    if not marker_path(user_data_dir).exists():
        write_keychain_mode(user_data_dir, mode)
    return mode


def open_sign_in_window(
    user_data_dir: Path,
    url: str | None = None,
    *,
    binary: Path = CHROME_BINARY,
) -> int:
    """Open Max's profile in an ordinary Chrome window; answers its pid.

    The window is detached (its own session, stdio to nowhere) and
    runs until the owner quits it; the runs' session must be closed
    first, as Chrome holds the profile while it runs.
    """
    checked = validate_sign_in_url(url)
    mode = _ready_profile(user_data_dir, binary)
    process = subprocess.Popen(
        sign_in_argv(user_data_dir, checked, mode, binary=binary),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return process.pid
