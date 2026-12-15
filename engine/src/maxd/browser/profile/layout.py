"""Pure layout rules for the Max Chrome profile and a cookie import."""

import json
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from maxd.browser.profile.local_state import LOCAL_STATE_NAME

CHROME_PROFILE_DIR_NAME = "chrome-profile"
MAX_PROFILE_DIR_NAME = "Default"
COOKIES_NAME = "Cookies"
COOKIES_JOURNAL_NAME = "Cookies-journal"
LOCAL_STORAGE_NAME = "Local Storage"

# Only the cookie store, the sidecars SQLite keeps beside it and the local
# storage tree are ever copied (Dot's ``browser/chrome_import.py`` copies the
# same set). Passwords, history, extensions and everything else in the
# source profile stay behind.
COOKIE_SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")
COOKIE_FILE_NAMES = (COOKIES_NAME, *(COOKIES_NAME + suffix for suffix in COOKIE_SIDECAR_SUFFIXES))


@dataclass(frozen=True, slots=True)
class MaxProfileLayout:
    """Where Max's own Chrome profile lives under the data directory."""

    user_data_dir: Path
    profile_dir: Path
    local_state_path: Path


def max_profile_layout(data_dir: Path) -> MaxProfileLayout:
    """Build the Max profile layout under ``<data_dir>/chrome-profile/``."""
    user_data_dir = data_dir / CHROME_PROFILE_DIR_NAME
    return MaxProfileLayout(
        user_data_dir=user_data_dir,
        profile_dir=user_data_dir / MAX_PROFILE_DIR_NAME,
        local_state_path=user_data_dir / LOCAL_STATE_NAME,
    )


def layout_for_user_data_dir(max_user_data_dir: Path) -> MaxProfileLayout:
    """Build the layout inside an already chosen Max user data directory."""
    return MaxProfileLayout(
        user_data_dir=max_user_data_dir,
        profile_dir=max_user_data_dir / MAX_PROFILE_DIR_NAME,
        local_state_path=max_user_data_dir / LOCAL_STATE_NAME,
    )


def cookie_files_to_copy(available_names: Collection[str]) -> tuple[str, ...]:
    """Choose which files a cookie import copies from a source profile.

    ``Cookies`` always, its SQLite sidecars only when present, nothing else.
    """
    return tuple(name for name in COOKIE_FILE_NAMES if name in available_names)


def minimal_local_state() -> str:
    """The smallest ``Local State`` that names Max's ``Default`` profile."""
    state = {
        "profile": {
            "info_cache": {MAX_PROFILE_DIR_NAME: {"name": MAX_PROFILE_DIR_NAME}},
            "last_used": MAX_PROFILE_DIR_NAME,
        }
    }
    return json.dumps(state, indent=2) + "\n"
