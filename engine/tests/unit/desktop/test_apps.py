"""Unit tests: the pure launch and activation rules of the open step (task 323).

Found on macOS 26 (tasks 314 and 315): maxd under MaxAgent could not open an
app that was not running, and activateWithOptions_ was refused in most tries.
"""

import pytest
from pydantic import ValidationError

from maxd.desktop.app_id import is_app_identifier, is_bundle_id
from maxd.desktop.apps import (
    Activation,
    AppInfo,
    OpenResult,
    bring_to_front,
    find_running,
    launch_with_retry,
    names_max,
    open_arguments,
    parse_lsappinfo,
    wait_until,
)
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopError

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
        AppInfo(512, "Finder", "com.apple.finder", "Finder"),
        AppInfo(4242, "TextEdit", "com.apple.TextEdit", "TextEdit"),
        AppInfo(77, "helper", None, ""),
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
    with pytest.raises(DesktopError, match="never a file"):
        open_arguments(app)


def test_open_arguments_pick_bundle_or_name() -> None:
    assert open_arguments("com.apple.TextEdit") == ("-b", "com.apple.TextEdit")
    assert open_arguments("TextEdit") == ("-a", "TextEdit")
    assert open_arguments("Visual Studio Code") == ("-a", "Visual Studio Code")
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
    shown = (AppInfo(5, "Hesap Makinesi", "com.apple.calculator", "Calculator"),)
    # A Turkish Mac shows the localized name; open -a takes the file name too.
    assert find_running(shown, "Calculator") == shown[0]
    assert find_running(shown, "hesap makinesi") == shown[0]
    chrome = "com.google.Chrome"
    twins = (AppInfo(1, "Chrome", chrome, "Chrome"), AppInfo(2, "Chrome", chrome, "Chrome"))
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

        def reopen() -> None:
            self.calls.append("reopen")
            if self.reopens:
                self.front = pid

        def wait(done: object, timeout_s: float) -> bool:
            self.waits.append(timeout_s)
            assert callable(done)
            return bool(done())

        return Activation(lambda: self.front, raise_app, reopen, wait)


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
