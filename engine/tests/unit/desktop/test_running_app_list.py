"""Task 610: app discovery does not expose protected apps, pids or paths."""

from maxd.agent.tools.desktop_apps import app_rows
from maxd.desktop.apps import AppInfo


def test_only_regular_usable_apps_are_named() -> None:
    candidates = [
        AppInfo(1, "Notes", "com.apple.Notes", "Notes", "/fixture/private", True),
        AppInfo(2, "Debug", "com.fixture.hidden", "", "/fixture/private", False),
        AppInfo(3, "Max", "dev.senoldogan.max", "", "", True),
        AppInfo(4, "Passwords", "com.apple.Passwords", "", "", True),
        AppInfo(5, "Setup", None, "", "", True),
        AppInfo(6, "Notes twin", "com.apple.notes", "", "", True),
    ]
    assert app_rows(candidates) == [{"name": "Notes", "bundle_id": "com.apple.Notes"}]
