"""Chrome's own saving stays off in Max's profile (docs/vault.md (c)).

Found in the PR #418 security review: the sign-in window is an ordinary
Chrome on Max's profile where the owner types passwords, and nothing turned
Chrome's password manager or autofill off there, so a password Chrome
offered to save would be filled later into pages a run drives, with no
engine fill, no trail and no card approval.
"""

import json
import stat
from pathlib import Path

from maxd.browser.profile.login import open_sign_in_window
from maxd.browser.profile.preferences import with_saving_off

OFF = {
    "credentials_enable_service": False,
    "credentials_enable_autosignin": False,
}


def _preferences(user_data_dir: Path) -> dict[str, object]:
    return json.loads((user_data_dir / "Default" / "Preferences").read_text(encoding="utf-8"))


def test_the_sign_in_window_opens_with_chrome_saving_off(tmp_path: Path) -> None:
    binary = tmp_path / "chrome"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    profile = tmp_path / "chrome-profile"

    open_sign_in_window(profile, None, binary=binary)

    written = _preferences(profile)
    assert {key: written[key] for key in OFF} == OFF
    assert written["autofill"] == {"profile_enabled": False, "credit_card_enabled": False}


def test_saving_off_keeps_the_other_preferences() -> None:
    kept = {"profile": {"name": "Default"}, "autofill": {"last_version": "1"}}

    changed = with_saving_off(kept)

    assert changed["profile"] == {"name": "Default"}
    assert changed["autofill"] == {
        "last_version": "1",
        "profile_enabled": False,
        "credit_card_enabled": False,
    }
    assert with_saving_off(changed) is changed
