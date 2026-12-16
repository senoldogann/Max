"""Which keychain encrypts the cookies in Max's Chrome profile.

Chrome encrypts every cookie it saves. An ordinary Chrome window and
branded Chrome under Playwright (once Playwright's mock switches are
dropped) take the key from the macOS Keychain (``Chrome Safe Storage``);
Playwright's bundled Chromium keeps the mock keychain, a fixed public
key. A profile written with one key cannot be read with the other, so
the sign-in window, an import of the owner's cookies and the runs'
sessions must agree. The profile records the key it was written with
in a marker file in the user data directory; importing the owner's
sign-ins marks it ``system``.

Ported from Dot's ``browser/keychain.py`` (c72dfdb3e), adapted: a
profile without a marker infers its mode from the channel that is
about to open it (branded Chrome is ``system``, the bundled Chromium
is ``mock``), which is how Max launched before the marker existed.
"""

from pathlib import Path
from typing import ClassVar, Literal

from maxd.browser.driver.types import BrowserDriverError

KeychainMode = Literal["mock", "system"]

MARKER_NAME = "max-keychain"
#: What Chrome needs to stay away from the Keychain; Playwright adds
#: the same two switches to its defaults on its own.
MOCK_SWITCHES: tuple[str, ...] = ("--use-mock-keychain", "--password-store=basic")
_MARKER_PREVIEW_CHARS = 40


class KeychainMarkerError(BrowserDriverError):
    """The profile's keychain marker cannot be read or understood.

    A driver error, so the browser tools report it to the model when
    the runs' session reads the marker as it launches (task 715), as
    ``MaxProfileHeldError`` already is.
    """

    code: ClassVar[str] = "keychain_marker_error"


def parse_marker(text: str | None, channel: str | None) -> KeychainMode:
    """The mode a marker's contents name, as a pure function.

    ``text`` is the marker file's contents, or ``None`` when there is
    no marker: then the mode is inferred from ``channel`` (branded
    Chrome writes with the system key, the bundled Chromium with the
    mock one). Anything else in the marker is an error, never a guess:
    opening the profile with the wrong key makes Chrome delete the
    cookies it cannot decrypt.
    """
    if text is None:
        return "system" if channel is not None else "mock"
    stripped = text.strip()
    if stripped == "mock":
        return "mock"
    if stripped == "system":
        return "system"
    raise KeychainMarkerError(
        "the keychain marker of the browser profile holds an unknown mode "
        f"{stripped[:_MARKER_PREVIEW_CHARS]!r}; expected 'mock' or 'system'"
    )


def marker_path(user_data_dir: Path) -> Path:
    """Where ``user_data_dir`` records its keychain mode."""
    return user_data_dir / MARKER_NAME


def read_keychain_mode(user_data_dir: Path, channel: str | None) -> KeychainMode:
    """The keychain the cookies in ``user_data_dir`` are written with."""
    marker = marker_path(user_data_dir)
    try:
        text: str | None = marker.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = None
    except OSError as error:
        raise KeychainMarkerError(
            f"the keychain marker of the browser profile could not be read: {error}"
        ) from error
    return parse_marker(text, channel)


def write_keychain_mode(user_data_dir: Path, mode: KeychainMode) -> None:
    """Record the keychain ``user_data_dir`` is written with.

    The directory must exist. The marker holds only the mode word.
    """
    marker_path(user_data_dir).write_text(f"{mode}\n", encoding="utf-8")


def keychain_switches(mode: KeychainMode) -> list[str]:
    """Switches that put an ordinary Chrome window on ``mode``'s keychain.

    The system keychain is what Chrome does by itself, so it needs no
    switch; the mock keychain is asked for explicitly.
    """
    return list(MOCK_SWITCHES) if mode == "mock" else []


def playwright_defaults_to_drop(mode: KeychainMode) -> list[str]:
    """Playwright default switches that would use a keychain other than ``mode``."""
    return list(MOCK_SWITCHES) if mode == "system" else []
