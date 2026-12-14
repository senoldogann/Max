"""Unit tests: MacDriver.open launches an app that is not running and activates it (task 323).

Found on macOS 26 (task 315): Max could not open an app that was not running.
"""

from pathlib import Path

import pytest

from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError
from support.fake_mac import FakeApp, FakeMac, NoWindowAX


def _live() -> bool:
    return True


def _driver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mac: FakeMac) -> MacDriver:
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (NoWindowAX(), None, None, mac, mac))
    monkeypatch.setattr("maxd.desktop.mac.OPEN_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)
    monkeypatch.setattr("maxd.desktop.launch.LAUNCH_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.launch.LAUNCH_POLL_SECONDS", 0.005)
    return driver


def test_open_launches_an_app_that_is_not_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("com.apple.TextEdit", 40, name="TextEdit")
    mac = FakeMac([owner], owner, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("com.apple.TextEdit", _live) == "com.apple.TextEdit"
    assert mac.launches == [(True, "/Applications/TextEdit.app")]
    assert mac.front is editor
    # Like focus, the owner's app comes back when the batch ends.
    assert driver.restore_focus() == "test.owner"


def test_open_by_name_returns_the_bundle_it_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("com.apple.TextEdit", 40, name="TextEdit")
    mac = FakeMac([owner], owner, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("TextEdit", _live) == "com.apple.TextEdit"
    assert mac.launches == [(True, "/Applications/TextEdit.app")]


def test_open_on_a_running_app_only_activates_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("com.apple.TextEdit", 40, name="TextEdit")
    mac = FakeMac([owner, editor], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("TextEdit", _live) == "com.apple.TextEdit"
    assert mac.launches == []
    assert mac.front is editor


def test_open_with_no_front_app_restores_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor = FakeApp("com.apple.TextEdit", 40)
    mac = FakeMac([], None, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("com.apple.TextEdit", _live) == "com.apple.TextEdit"
    assert driver.restore_focus() is None


def test_an_app_that_never_starts_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    owner = FakeApp("test.owner", 3)
    mac = FakeMac([owner], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    # Resolved before launching: a missing app is named as missing,
    # and nothing is launched for it (task 323).
    with pytest.raises(DesktopError, match="No installed Mac app"):
        driver.open("com.example.Missing", _live)
    assert mac.launches == []
    assert driver.restore_focus() is None


def test_an_opened_app_that_never_comes_forward_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    stuck = FakeApp("com.example.Stuck", 41, raises=False, reopens=False)
    mac = FakeMac([owner], owner, installed_apps=[stuck])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="could not be brought forward"):
        driver.open("com.example.Stuck", _live)
    assert driver.restore_focus() is None


@pytest.mark.parametrize("app", ["dev.senoldogan.max", "dev.senoldogan.max.agent", "Max", "MAX"])
def test_open_refuses_max_before_launching(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, app: str
) -> None:
    owner = FakeApp("test.owner", 3)
    mac = FakeMac([owner], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="cannot control itself"):
        driver.open(app, _live)
    assert mac.launches == []


def test_an_app_name_that_turns_out_to_be_max_is_not_activated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    disguised = FakeApp("dev.senoldogan.max", 5, name="Helper")
    mac = FakeMac([owner, disguised], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="cannot control itself"):
        driver.open("Helper", _live)
    assert disguised.activated == 0


@pytest.mark.parametrize(
    "app", ["/Applications/Mail.app", "https://example.com", "com.apple.SecurityAgent"]
)
def test_open_refuses_what_is_not_an_allowed_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, app: str
) -> None:
    owner = FakeApp("test.owner", 3)
    mac = FakeMac([owner], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError):
        driver.open(app, _live)
    assert mac.launches == []


def test_open_by_file_name_finds_an_app_shown_under_a_localized_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """lsappinfo lists the localized name; open -a takes the file name (a Turkish Mac)."""
    owner = FakeApp("test.owner", 3)
    calculator = FakeApp("com.apple.calculator", 44, name="Hesap Makinesi", file_name="Calculator")
    mac = FakeMac([owner], owner, installed_apps=[calculator])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("Calculator", _live) == "com.apple.calculator"
    assert mac.launches == [(True, "/Applications/Calculator.app")]
