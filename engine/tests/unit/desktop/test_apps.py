"""Unit tests: the pure launch and activation rules of the open step (task 323).

Found on macOS 26 (tasks 314 and 315): maxd under MaxAgent could not open an
app that was not running, and activateWithOptions_ was refused in most tries.
"""

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from maxd.desktop import launch
from maxd.desktop.app_id import is_app_identifier, is_bundle_id
from maxd.desktop.apps import (
    Activation,
    AppInfo,
    InstalledApp,
    OpenResult,
    bring_to_front,
    find_running,
    launch_arguments,
    launch_with_retry,
    names_max,
    parse_lsappinfo,
    wait_until,
)
from maxd.desktop.input import Step
from maxd.desktop.launch import (
    LSAPPINFO_TIMEOUT_SECONDS,
    OPEN_TIMEOUT_SECONDS,
    LaunchServices,
    WorkspaceClass,
    still_running,
    wait_running,
)
from maxd.desktop.service import DesktopError
from support.fake_mac import NoWindowAX

_LSAPPINFO = """\
 1) "Finder" ASN:0x0-0x1001:
    bundleID="com.apple.finder"
    bundle path="/System/Library/CoreServices/Finder.app"
    executable path="/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder"
    pid = 512 type="Foreground" flavor=3 Version="15.0" fileType="APPL" creator="MACS"
 2) "TextEdit" ASN:0x0-0x2002:
    bundleID="com.apple.TextEdit"
    bundle path="/System/Applications/TextEdit.app"
    pid = 4242 type="Foreground" flavor=3 Version="1.20"
 3) "Launching" ASN:0x0-0x3003:
    bundleID="test.launching"
 4) "helper" ASN:0x0-0x4004:
    pid = 77 type="BackgroundOnly" flavor=3
"""


def test_lsappinfo_lists_running_apps_and_skips_one_still_launching() -> None:
    assert parse_lsappinfo(_LSAPPINFO) == (
        AppInfo(
            512,
            "Finder",
            "com.apple.finder",
            "Finder",
            "/System/Library/CoreServices/Finder.app",
            True,
        ),
        AppInfo(
            4242,
            "TextEdit",
            "com.apple.TextEdit",
            "TextEdit",
            "/System/Applications/TextEdit.app",
            True,
        ),
        AppInfo(77, "helper", None, "", "", False),
    )
    assert parse_lsappinfo("") == ()


@pytest.mark.parametrize(
    "app",
    ["com.apple.TextEdit", "TextEdit", "Visual Studio Code", "Ses Kaydedici", "Mr. Notes"],
)
def test_an_app_is_a_bundle_id_or_a_name(app: str) -> None:
    assert is_app_identifier(app)


@pytest.mark.parametrize(
    "app",
    [
        "/Applications/TextEdit.app",
        "TextEdit.app",
        "~/Desktop/note.txt",
        "./script",
        "file:///etc/hosts",
        "https://example.com",
        "mailto:someone",
        "-n",
        "--args",
        "Mail\nfile.eml",
        " TextEdit",
        "C:\\x",
    ],
)
def test_a_path_link_or_option_is_never_an_app(app: str) -> None:
    assert not is_app_identifier(app)


def test_launch_arguments_open_the_exact_path_in_the_background() -> None:
    # Task 323: never -b/-a, which Launch Services would resolve again
    # case-insensitively or by name, past the refusals.
    path = "/System/Applications/TextEdit.app"
    assert launch_arguments(path, True) == ("-g", path)
    assert launch_arguments(path, False) == (path,)
    with pytest.raises(DesktopError, match="could not be opened"):
        launch_arguments("TextEdit", True)
    assert is_bundle_id("com.apple.TextEdit")
    assert not is_bundle_id("TextEdit")
    assert not is_bundle_id("Mr. Notes")


def test_max_is_named_by_name_too() -> None:
    assert names_max("Max")
    assert names_max("maxagent")
    assert not names_max("Maxi")


def test_the_open_step_takes_an_app_only() -> None:
    step = Step.model_validate({"action": "open", "app": "com.apple.TextEdit"})
    assert (step.action, step.app) == ("open", "com.apple.TextEdit")
    for bad in (
        {"action": "open"},
        {"action": "open", "app": "/Applications/Mail.app"},
        {"action": "open", "app": "https://example.com"},
        {"action": "open", "app": "Mail", "text": "file.eml"},
        {"action": "open", "app": "Mail", "ref": "a1"},
    ):
        with pytest.raises(ValidationError):
            Step.model_validate(bad)


def test_find_running_by_bundle_then_name() -> None:
    apps = parse_lsappinfo(_LSAPPINFO)
    assert find_running(apps, "com.apple.TextEdit") == apps[1]
    assert find_running(apps, "textedit") == apps[1]
    assert find_running(apps, "com.apple.Notes") is None
    shown = (
        AppInfo(
            5,
            "Hesap Makinesi",
            "com.apple.calculator",
            "Calculator",
            "/System/Applications/Calculator.app",
            True,
        ),
    )
    # A Turkish Mac shows the localized name; open -a takes the file name too.
    assert find_running(shown, "Calculator") == shown[0]
    assert find_running(shown, "hesap makinesi") == shown[0]
    chrome = "com.google.Chrome"
    twins = (
        AppInfo(1, "Chrome", chrome, "Chrome", "/Applications/Google Chrome.app", True),
        AppInfo(2, "Chrome", chrome, "Chrome", "/Applications/Google Chrome.app", True),
    )
    with pytest.raises(DesktopError, match="Choose one"):
        find_running(twins, "com.google.Chrome")


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_launch_retries_only_while_the_app_is_still_quitting() -> None:
    clock = _Clock()
    results = [OpenResult(1, "LSOpenURLsWithRole() failed with error -600"), OpenResult(0, "")]
    launch_with_retry(lambda: results.pop(0), clock.sleep, 6, 0.5)
    assert clock.sleeps == [0.5]

    busy = OpenResult(1, "error -600")
    runs: list[int] = []

    def always_busy() -> OpenResult:
        runs.append(1)
        return busy

    with pytest.raises(DesktopError, match="could not be opened"):
        launch_with_retry(always_busy, clock.sleep, 3, 0.5)
    assert len(runs) == 3

    runs.clear()

    def missing() -> OpenResult:
        runs.append(1)
        return OpenResult(1, "Unable to find application named 'Nope'")

    with pytest.raises(DesktopError, match="could not be opened"):
        launch_with_retry(missing, clock.sleep, 6, 0.5)
    assert len(runs) == 1


class _Screen:
    """The window server's front pid, and what each way of activating does."""

    def __init__(self, front: int, raises: bool, reopens: bool) -> None:
        self.front = front
        self.raises = raises
        self.reopens = reopens
        self.calls: list[str] = []
        self.waits: list[float] = []

    def effects(self, pid: int) -> Activation:
        def raise_app() -> None:
            self.calls.append("raise")
            if self.raises:
                self.front = pid

        def reopen() -> bool:
            self.calls.append("reopen")
            if self.reopens:
                self.front = pid
            return True

        def wait(done: object, timeout_s: float) -> bool:
            self.waits.append(timeout_s)
            assert callable(done)
            return bool(done())

        return Activation(lambda: self.front, raise_app, reopen, wait, lambda: False)


def test_an_app_already_in_front_is_left_alone() -> None:
    screen = _Screen(7, True, True)
    assert bring_to_front(7, screen.effects(7), 1.0)
    assert screen.calls == []


def test_activation_tries_ax_first() -> None:
    screen = _Screen(9, True, True)
    assert bring_to_front(7, screen.effects(7), 1.0)
    assert screen.calls == ["raise"]
    assert screen.waits == [0.5]


def test_activation_falls_back_to_launch_services() -> None:
    screen = _Screen(9, False, True)
    assert bring_to_front(7, screen.effects(7), 1.0)
    assert screen.calls == ["raise", "reopen"]
    assert screen.waits == [0.5, 1.0]


def test_an_activation_the_window_server_never_shows_fails() -> None:
    screen = _Screen(9, False, False)
    assert not bring_to_front(7, screen.effects(7), 1.0)
    assert screen.calls == ["raise", "reopen"]


def test_wait_until_is_bounded_by_its_deadline() -> None:
    clock = _Clock()
    assert not wait_until(lambda: False, clock.time, clock.sleep, 0.1, 0.025)
    assert clock.now == pytest.approx(0.1)
    clock = _Clock()
    answers = [False, True]
    assert wait_until(lambda: answers.pop(0), clock.time, clock.sleep, 1.0, 0.025)
    assert clock.sleeps == [0.025]


class _ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _Vanishing:
    """An app listed once after launch, then gone (it crashed)."""

    def __init__(self) -> None:
        self.reads = 0

    def running(self) -> list[AppInfo]:
        self.reads += 1
        if self.reads == 1:
            return [
                AppInfo(40, "Editor", "test.editor", "Editor", "/Applications/Editor.app", True)
            ]
        return []

    def installed(self, selector: str) -> list[InstalledApp]:
        return []

    def launch(
        self, path: str, background: bool, bundle_id: str, sleep: Callable[[float], None]
    ) -> None:
        raise AssertionError("not launched in this test")

    def raise_app(self, pid: int) -> None:
        raise AssertionError("not raised in this test")

    def ax_frontmost(self, pid: int) -> bool:
        raise AssertionError("not read in this test")


def test_a_launched_app_that_disappears_fails_at_the_liveness_check() -> None:
    clock = _ManualClock()
    apps = _Vanishing()
    running = wait_running(apps, "test.editor", clock.time, clock.sleep)
    assert not still_running(apps, running.pid)
    # No settle time was waited out: the injected clock never moved.
    assert clock.now == 0.0


def test_command_timeouts_are_seconds_not_half_a_minute() -> None:
    assert LSAPPINFO_TIMEOUT_SECONDS == 5.0
    assert OPEN_TIMEOUT_SECONDS == 10.0


def test_a_failed_open_and_a_failed_lsappinfo_are_logged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class _Done:
        def __init__(self, returncode: int) -> None:
            self.returncode = returncode
            self.stdout = ""
            self.stderr = "nope"

    def fail(arguments: list[str], timeout_s: float) -> _Done:
        return _Done(1)

    monkeypatch.setattr(launch, "_run", fail)
    services = LaunchServices(
        cast(launch.AX, NoWindowAX()), cast(WorkspaceClass, _NoWorkspace()), tmp_path
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(DesktopError, match="could not be opened"):
            services.launch("/Applications/Editor.app", True, "test.editor", time.sleep)
        with pytest.raises(DesktopError, match="could not be read"):
            services.running()
    assert "desktop_open_failed" in caplog.text
    assert "desktop_lsappinfo_failed" in caplog.text
    # Structured fields, never interpolated into the message; the bundle
    # ID and its allowed root, never the path (task 323 round 2).
    records = [record for record in caplog.records if record.msg == "desktop_open_failed"]
    assert records and records[0].__dict__["bundle_id"] == "test.editor"
    assert records[0].__dict__["root"] == "/Applications"
    assert "path" not in records[0].__dict__


class _NoWorkspace:
    def sharedWorkspace(self) -> "_NoWorkspace":
        return self

    def URLsForApplicationsWithBundleIdentifier_(self, bundle_id: str) -> list[object]:
        return []

    def fullPathForApplication_(self, name: str) -> None:
        return None
