"""Unit tests: refused apps and allowed folders, round 2 (task 323).

Found by the PR #311 re-check: a name matching two bundle IDs skipped the
refusal, CoreServices was an allowed root, the gate created approval
cards for system agents, a non-DesktopError skipped giving focus back,
logs carried full bundle paths, and lsappinfo state flags hid regular
apps. Each test here fails on that code.
"""

import asyncio
import logging
import plistlib
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.presentation import approval_presentation
from maxd.approvals.types import ApprovalTitleArgs
from maxd.desktop import launch
from maxd.desktop.apps import FINDER_PATH, InstalledApp, choose_installed, parse_lsappinfo
from maxd.desktop.launch import LaunchServices, WorkspaceClass, installed_at
from maxd.desktop.mac import MacDriver
from maxd.desktop.protected import REFUSED_APP_BUNDLE_IDS
from maxd.desktop.service import DesktopError
from maxd.schedules.models import ApprovalMode
from support.fake_mac import FakeApp, FakeMac, NoWindowAX
from support.policy_fixture import PolicyFixture


def _live() -> bool:
    return True


def _driver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mac: FakeMac) -> MacDriver:
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (NoWindowAX(), None, None, mac, mac))
    monkeypatch.setattr("maxd.desktop.mac.OPEN_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)
    monkeypatch.setattr("maxd.desktop.launch.LAUNCH_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr("maxd.desktop.launch.LAUNCH_POLL_SECONDS", 0.005)
    return driver


@pytest.mark.parametrize(
    ("refused", "regular", "good_regular"),
    [
        ("com.apple.ScreenSaver.Engine", False, True),
        # The regular filter leaves only the refused app: it was opened.
        ("com.apple.ScreenSaver.Engine", True, False),
        ("com.apple.Passwords", True, True),
        ("com.apple.SecurityAgent", False, True),
    ],
)
def test_a_refused_app_is_refused_beside_a_regular_namesake(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    refused: str,
    regular: bool,
    good_regular: bool,
) -> None:
    """Two IDs under one name: the refused one decides, not the filter."""
    owner = FakeApp("test.owner", 3)
    bad = FakeApp(
        refused,
        5,
        name="Shared",
        path="/Applications/Shared.app",
        regular=regular,
    )
    good = FakeApp(
        "test.shared", 6, name="Shared", path="/Applications/Shared Two.app", regular=good_regular
    )
    mac = FakeMac([owner], owner, installed_apps=[bad, good])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="refused app"):
        driver.open("Shared", _live)
    assert mac.launches == []


def test_finder_opens_from_its_exact_coreservices_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    finder = FakeApp("com.apple.finder", 5, name="Finder", path=FINDER_PATH)
    mac = FakeMac([owner], owner, installed_apps=[finder])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("Finder", _live) == "com.apple.finder"
    assert mac.launches == [(True, FINDER_PATH)]
    assert driver.open("com.apple.finder", _live) == "com.apple.finder"


@pytest.mark.parametrize(
    ("bundle", "name"),
    [("com.apple.SetupAssistant", "Setup Assistant"), ("com.apple.Installer", "Installer")],
)
@pytest.mark.parametrize("form", ["name", "bundle"])
def test_coreservices_apps_other_than_finder_are_outside_the_folders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bundle: str, name: str, form: str
) -> None:
    owner = FakeApp("test.owner", 3)
    app = FakeApp(bundle, 5, name=name, path=f"/System/Library/CoreServices/{name}.app")
    mac = FakeMac([owner], owner, installed_apps=[app])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="outside the folders"):
        driver.open(name if form == "name" else bundle, _live)
    assert mac.launches == []


@pytest.mark.parametrize("mode", ["ask_risky", "full_auto"])
@pytest.mark.parametrize("bundle", sorted(REFUSED_APP_BUNDLE_IDS))
def test_the_gate_hard_denies_every_refused_app_without_a_card(
    tmp_path: Path, bundle: str, mode: ApprovalMode
) -> None:
    fixture = PolicyFixture(tmp_path, timeout=0.05)
    run = fixture.run(mode)

    decision = asyncio.run(
        fixture.gate.check(
            run, "desktop_act", ToolTarget("", "open", name="App", app_bundle_id=bundle)
        )
    )

    assert not decision.allowed
    assert "Do not retry" in decision.reason
    assert fixture.store.list(["pending"], 10) == []


def test_the_open_card_shows_the_app_name_and_bundle_id() -> None:
    card = approval_presentation(
        "desktop_act",
        "desktop_control",
        ToolTarget("", "open", name="TextEdit", app_bundle_id="com.apple.TextEdit"),
    )
    rows = {row.label: row.value for row in card.details}
    assert rows["App"] == "TextEdit (com.apple.TextEdit)"
    assert "Control" not in rows
    # The title names the app only: the app's name is not a control in it.
    assert card.title_args == ApprovalTitleArgs(app="com.apple.TextEdit")


def test_a_click_card_still_names_its_control_in_the_title() -> None:
    card = approval_presentation(
        "desktop_act",
        "desktop_control",
        ToolTarget("", "click", name="Save", app_bundle_id="com.apple.TextEdit"),
    )
    assert card.title_args == ApprovalTitleArgs(app="com.apple.TextEdit", control="Save")


def test_a_non_desktop_error_still_gives_focus_back_and_propagates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("test.editor", 40, name="Editor", steals_focus=True)
    mac = FakeMac([owner], owner, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)
    boom = RuntimeError("boom")

    def explode(
        path: str, background: bool, bundle_id: str, sleep: Callable[[float], None]
    ) -> None:
        mac.front = editor
        raise boom

    monkeypatch.setattr(mac, "launch", explode)
    with pytest.raises(RuntimeError) as caught:
        driver.open("test.editor", _live)
    assert caught.value is boom
    assert mac.front is owner


def test_lsappinfo_state_flags_keep_a_foreground_app_regular() -> None:
    text = """\
 1) "TextEdit" ASN:0x0-0x2002:
    bundleID="com.apple.TextEdit"
    bundle path="/System/Applications/TextEdit.app"
    pid = 4242 !signalled !cgsConnection type="Foreground" flavor=3
"""
    (app,) = parse_lsappinfo(text)
    assert app.regular
    assert app.pid == 4242


def _bundle(folder: Path, name: str, bundle_id: str, **flags: object) -> Path:
    bundle = folder / f"{name}.app"
    (bundle / "Contents").mkdir(parents=True)
    info: dict[str, object] = {"CFBundleIdentifier": bundle_id, "CFBundleName": name, **flags}
    with (bundle / "Contents" / "Info.plist").open("wb") as plist_file:
        plistlib.dump(info, plist_file)
    return bundle


class _Url:
    def __init__(self, path: str) -> None:
        self._path = path

    def path(self) -> str:
        return self._path


class _Workspace:
    """Launch Services answering every bundle ID with the given bundle paths."""

    def __init__(self, paths: list[str]) -> None:
        self._paths = paths

    def sharedWorkspace(self) -> "_Workspace":
        return self

    def URLsForApplicationsWithBundleIdentifier_(self, bundle_id: str) -> list[_Url]:
        return [_Url(path) for path in self._paths]

    def fullPathForApplication_(self, name: str) -> None:
        return None


def _services_with_copies(home: Path, paths: list[str]) -> LaunchServices:
    return LaunchServices(
        cast(launch.AX, NoWindowAX()), cast(WorkspaceClass, _Workspace(paths)), home
    )


def _services(home: Path) -> LaunchServices:
    return _services_with_copies(home, [])


def test_installed_at_reads_a_real_bundle_and_refuses_an_unreadable_one(
    tmp_path: Path,
) -> None:
    good = _bundle(tmp_path, "Editor", "test.editor")
    assert installed_at(str(good)) == InstalledApp(
        str(good.resolve()), "test.editor", "Editor", True
    )
    helper = _bundle(tmp_path, "Helper", "test.helper", LSUIElement=True)
    assert installed_at(str(helper)) == InstalledApp(
        str(helper.resolve()), "test.helper", "Helper", False
    )
    broken = tmp_path / "Broken.app"
    (broken / "Contents").mkdir(parents=True)
    (broken / "Contents" / "Info.plist").write_bytes(b"not a plist")
    assert installed_at(str(broken)) is None
    assert installed_at(str(tmp_path / "Missing.app")) is None


def test_named_scan_finds_a_bundle_in_the_home_applications_folder(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    applications = tmp_path / "Applications"
    applications.mkdir()
    _bundle(applications, "Editor", "test.editor")
    broken = applications / "Broken.app"
    (broken / "Contents").mkdir(parents=True)
    (broken / "Contents" / "Info.plist").write_bytes(b"not a plist")
    also_broken = applications / "AlsoBroken.app"
    (also_broken / "Contents").mkdir(parents=True)

    with caplog.at_level(logging.WARNING):
        found = _services(tmp_path).installed("editor")

    assert [app.bundle_id for app in found] == ["test.editor"]
    # One line for the whole scan, root and count, never a path.
    records = [r for r in caplog.records if r.msg == "desktop_app_plist_unreadable"]
    assert len(records) == 1
    assert records[0].__dict__["root"] == "~/Applications"
    assert records[0].__dict__["count"] == 2
    assert "path" not in records[0].__dict__
    assert str(tmp_path) not in caplog.text


def test_unreadable_bundles_are_counted_under_their_own_root(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    in_home = tmp_path / "Applications" / "Broken.app"
    (in_home / "Contents").mkdir(parents=True)
    outside = tmp_path / "elsewhere" / "Broken.app"
    (outside / "Contents").mkdir(parents=True)
    services = _services_with_copies(tmp_path, [str(in_home), str(outside)])

    with caplog.at_level(logging.WARNING):
        assert services.installed("test.broken") == ()

    records = [r for r in caplog.records if r.msg == "desktop_app_plist_unreadable"]
    assert {(r.__dict__["root"], r.__dict__["count"]) for r in records} == {
        ("~/Applications", 1),
        (None, 1),
    }
    assert str(tmp_path) not in caplog.text


def test_a_symlink_into_an_allowed_folder_counts_as_where_it_really_sits(
    tmp_path: Path,
) -> None:
    applications = tmp_path / "Applications"
    applications.mkdir()
    outside = _bundle(tmp_path / "elsewhere", "Editor", "test.editor")
    (applications / "Editor.app").symlink_to(outside, target_is_directory=True)

    found = _services(tmp_path).installed("Editor")

    assert [app.path for app in found] == [str(outside.resolve())]
    with pytest.raises(DesktopError, match="outside the folders"):
        choose_installed("Editor", found, tmp_path)
