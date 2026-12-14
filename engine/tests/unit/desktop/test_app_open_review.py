"""Unit tests: the review of PR #311 (task 323) on opening apps.

Safari sits in the Cryptex volume on macOS 26, an app name may carry a dot,
an open must stop polling once its run has ended, and a frontmost app with
no on-screen window is in front. Each test here fails on the reviewed code.
"""

import plistlib
import time
from pathlib import Path
from typing import cast

import pytest

from maxd.desktop import launch
from maxd.desktop.apps import InstalledApp, choose_installed
from maxd.desktop.launch import LaunchServices, WorkspaceClass, installed_at
from maxd.desktop.mac import MacDriver
from maxd.desktop.opening import OPEN_STOPPED
from maxd.desktop.service import DesktopError
from support.fake_mac import FakeApp, FakeMac, NoWindowAX

_SAFARI_LINK = Path("/Applications/Safari.app")


def _live() -> bool:
    return True


def _driver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mac: FakeMac) -> MacDriver:
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (NoWindowAX(), None, None, mac, mac))
    monkeypatch.setattr("maxd.desktop.mac.OPEN_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)
    monkeypatch.setattr("maxd.desktop.launch.LAUNCH_POLL_SECONDS", 0.005)
    return driver


@pytest.mark.parametrize(
    "folder",
    [
        "/System/Volumes/Preboot/Cryptexes/App/System/Applications",
        "/System/Cryptexes/App/System/Applications",
    ],
)
def test_safari_in_the_cryptex_volume_may_be_opened(tmp_path: Path, folder: str) -> None:
    safari = InstalledApp(f"{folder}/Safari.app", "com.apple.Safari", "Safari", True)
    assert choose_installed("Safari", [safari], tmp_path) == safari


@pytest.mark.skipif(not _SAFARI_LINK.is_symlink(), reason="Safari is not a Cryptex symlink here")
def test_the_real_safari_symlink_resolves_to_an_allowed_folder(tmp_path: Path) -> None:
    safari = installed_at(str(_SAFARI_LINK))
    assert safari is not None
    assert choose_installed("Safari", [safari], tmp_path).bundle_id == "com.apple.Safari"


class _NoBundleIds:
    """Launch Services that knows no bundle ID and no localized name."""

    def sharedWorkspace(self) -> "_NoBundleIds":
        return self

    def URLsForApplicationsWithBundleIdentifier_(self, bundle_id: str) -> list[object]:
        return []

    def fullPathForApplication_(self, name: str) -> None:
        return None


def test_a_name_with_a_dot_is_found_by_name(tmp_path: Path) -> None:
    bundle = tmp_path / "Applications" / "draw.io.app"
    (bundle / "Contents").mkdir(parents=True)
    with (bundle / "Contents" / "Info.plist").open("wb") as plist_file:
        plistlib.dump({"CFBundleIdentifier": "com.jgraph.drawio.desktop"}, plist_file)
    services = LaunchServices(
        cast(launch.AX, NoWindowAX()), cast(WorkspaceClass, _NoBundleIds()), tmp_path
    )

    assert [app.bundle_id for app in services.installed("draw.io")] == ["com.jgraph.drawio.desktop"]


def test_a_stopped_run_ends_the_open_at_the_next_poll(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    stuck = FakeApp("test.stuck", 40, name="Stuck", appears=False)
    mac = FakeMac([owner], owner, installed_apps=[stuck])
    driver = _driver(monkeypatch, tmp_path, mac)
    # A launch that would wait out half a minute without the run's check.
    monkeypatch.setattr("maxd.desktop.launch.LAUNCH_SETTLE_SECONDS", 30.0)
    checks: list[bool] = []

    def live() -> bool:
        checks.append(len(checks) < 2)
        return checks[-1]

    started = time.monotonic()
    with pytest.raises(DesktopError, match=OPEN_STOPPED):
        driver.open("test.stuck", live)
    assert time.monotonic() - started < 2.0
    assert len(checks) == 3
    assert mac.front is owner


def test_a_frontmost_app_without_a_window_counts_as_brought_forward(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    finder = FakeApp("com.apple.finder", 50, name="Finder", windowless=True)
    mac = FakeMac([owner, finder], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("com.apple.finder", _live) == "com.apple.finder"
    assert mac.ax_front is finder
    assert mac.launches == []


def test_a_windowless_app_that_is_not_frontmost_still_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    finder = FakeApp(
        "com.apple.finder", 50, name="Finder", windowless=True, raises=False, reopens=False
    )
    mac = FakeMac([owner, finder], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="could not be brought forward"):
        driver.open("com.apple.finder", _live)
