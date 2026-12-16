"""Keep session cookies across Chrome starts on Max's profile.

Chrome writes cookies with no expiry into the profile while it runs
and deletes them as it starts again, unless its last run crashed:
then it gives them back. Imported sign-ins and sign-ins made in the
ordinary sign-in window often live in such cookies, so before every
start on the profile its preferences say the last run crashed, and
Chrome starts with ``--hide-crash-restore-bubble`` so no restore
bubble or page comes with them. Ported from Dot's
``browser/profiles.py`` ``keep_session_cookies`` (c72dfdb3e), where
this was measured with Chrome 155: a session cookie came back after
each restart and no tab did.

Only ``profile.exit_type``/``profile.exited_cleanly`` are touched;
the rest of the preferences stay as they are, and nothing the file
holds is put into an error (it can name signed-in accounts).
"""

import contextlib
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import ClassVar, cast

from maxd.browser.driver.types import BrowserDriverError
from maxd.browser.profile.layout import MAX_PROFILE_DIR_NAME

PREFERENCES_NAME = "Preferences"
#: Hides the "restore pages" bubble the crashed exit would otherwise show.
HIDE_CRASH_BUBBLE = "--hide-crash-restore-bubble"


class PreferencesError(BrowserDriverError):
    """The profile's preferences could not be read or kept.

    A driver error, so the browser tools report it to the model when
    the runs' session keeps the preferences as it launches (task 715).
    """

    code: ClassVar[str] = "preferences_error"


def preferences_path(user_data_dir: Path) -> Path:
    """Where Chrome keeps the ``Default`` profile's preferences."""
    return user_data_dir / MAX_PROFILE_DIR_NAME / PREFERENCES_NAME


def with_crashed_exit(preferences: Mapping[str, object]) -> Mapping[str, object]:
    """``preferences`` saying the last run crashed; other keys kept.

    Pure. A ``profile`` value that is not an object is refused rather
    than replaced: it is Chrome's own state in a shape not known here.
    """
    profile = preferences.get("profile", {})
    if not isinstance(profile, dict):
        raise PreferencesError("Chrome's preferences keep the profile state in an unknown shape")
    kept = cast(dict[str, object], profile)
    if kept.get("exit_type") == "Crashed" and kept.get("exited_cleanly") is False:
        return preferences
    return {
        **preferences,
        "profile": {**kept, "exit_type": "Crashed", "exited_cleanly": False},
    }


#: Chrome's own password, card and address saving and filling, turned off in
#: Max's profile (docs/vault.md (c)): a password the owner types in the sign-in
#: window must not be saved there and filled later into pages a run drives,
#: with no engine fill, no trail and no card approval.
SAVING_OFF: Mapping[str, Mapping[str, bool] | bool] = {
    "credentials_enable_service": False,
    "credentials_enable_autosignin": False,
    "autofill": {"profile_enabled": False, "credit_card_enabled": False},
}


def with_saving_off(preferences: Mapping[str, object]) -> Mapping[str, object]:
    """``preferences`` with Chrome's own saving off; other keys kept. Pure."""
    changed: dict[str, object] = dict(preferences)
    for key, value in SAVING_OFF.items():
        current = preferences.get(key)
        if isinstance(value, Mapping) and isinstance(current, dict):
            changed[key] = {**cast(dict[str, object], current), **value}
        else:
            changed[key] = dict(value) if isinstance(value, Mapping) else value
    return preferences if changed == preferences else changed


def _read(path: Path) -> dict[str, object]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as error:
        raise PreferencesError("Chrome's preferences of the profile could not be read") from error
    try:
        parsed = cast(object, json.loads(text))
    except ValueError as error:
        raise PreferencesError("Chrome's preferences of the profile are not JSON") from error
    if not isinstance(parsed, dict):
        raise PreferencesError("Chrome's preferences of the profile are not a JSON object")
    return cast(dict[str, object], parsed)


def keep_session_cookies(user_data_dir: Path, *, create: bool) -> None:
    """Say the last run on the profile crashed, before Chrome starts.

    Blocking, and only while no Chrome holds the profile. A profile
    with no preferences yet has nothing to keep, so nothing is
    written unless ``create`` says it was just given cookies (an
    import), which Chrome would delete as it first starts on them.
    """
    path = preferences_path(user_data_dir)
    kept = _read(path)
    if not kept and not create:
        return
    _write(path, kept, with_crashed_exit(kept))


def turn_off_chrome_saving(user_data_dir: Path) -> None:
    """Turn Chrome's own saving off before any Chrome starts on the profile.

    Blocking, and only while no Chrome holds the profile. Written even
    on a fresh profile, so the first window never offers to save.
    """
    path = preferences_path(user_data_dir)
    kept = _read(path)
    _write(path, kept, with_saving_off(kept))


def _write(path: Path, kept: Mapping[str, object], changed: Mapping[str, object]) -> None:
    if changed is kept:
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".Preferences.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temp_file:
            json.dump(changed, temp_file)
            temp_file.write("\n")
            temp_file.flush()
            os.fsync(temp_file.fileno())
        temp_path.chmod(0o600)
        os.replace(temp_path, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            temp_path.unlink()
        raise
