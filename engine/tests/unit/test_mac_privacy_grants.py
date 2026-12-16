"""Max.app carries what macOS needs to ask for maxd's privacy grants.

Found on the owner's Mac on 2026-12-16: Contacts, Calendars and Reminders
never prompted. tccd attributes a request from maxd (spawned by MaxAgent, a
login item inside Max.app) to the subject ``dev.senoldogan.max`` and then
refused it: "requires entitlement com.apple.security.personal-information.
calendars but it is missing" and "without NSRemindersUsageDescription key".
MaxAgent had both; Max.app had neither, so no prompt ever appeared and the
apps never showed up in System Settings.
"""

import json
import plistlib
from pathlib import Path

APPS = Path(__file__).parents[3] / "apps"

#: The usage keys tccd checks on Max.app for the grants maxd asks for.
USAGE_KEYS = (
    "NSContactsUsageDescription",
    "NSCalendarsFullAccessUsageDescription",
    "NSCalendarsUsageDescription",
    "NSRemindersFullAccessUsageDescription",
    "NSRemindersUsageDescription",
)


def _mac_target_settings() -> str:
    text = (APPS / "project.yml").read_text()
    start = text.index("\n  MaxMac:\n")
    end = text.index("\n  Max", start + 1)
    return text[start:end]


def test_max_app_has_the_personal_information_entitlements() -> None:
    with (APPS / "mac/MaxMac.entitlements").open("rb") as handle:
        entitlements = plistlib.load(handle)
    assert entitlements["com.apple.security.personal-information.addressbook"] is True
    assert entitlements["com.apple.security.personal-information.calendars"] is True


def test_max_app_has_every_usage_key_in_english_and_turkish() -> None:
    settings = _mac_target_settings()
    strings = json.loads((APPS / "mac/InfoPlist.xcstrings").read_text())["strings"]
    for key in USAGE_KEYS:
        assert f"INFOPLIST_KEY_{key}:" in settings, key
        localizations = strings[key]["localizations"]
        assert localizations["en"]["stringUnit"]["value"], key
        assert localizations["tr"]["stringUnit"]["value"], key
