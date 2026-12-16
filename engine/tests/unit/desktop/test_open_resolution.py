"""Unit tests: an open selector resolves before anything launches (task 323).

Found by the PR #311 review: refusals ran on the raw string while Launch
Services resolves case-insensitively and by name, so ``Dev.Senoldogan.Max``,
``Passwords`` or ``ScreenSaverEngine`` reached ``open`` unchecked, a
wrong-case bundle ID then reported "did not start", and a failed open
never gave the owner's front app back. Each test here fails on that code.
"""

import asyncio
import logging
from pathlib import Path
from time import monotonic

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, DesktopService
from support.fake_mac import FakeApp, FakeMac, NoWindowAX

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))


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


#: Every refused app: its bundle ID, its app name, where it sits, its type.
_REFUSED = [
    ("dev.senoldogan.max", "Max", "/Applications/Max.app", True),
    (
        "dev.senoldogan.max.agent",
        "MaxAgent",
        "/Applications/Max.app/Contents/Library/LoginItems/MaxAgent.app",
        False,
    ),
    ("com.apple.Passwords", "Passwords", "/System/Applications/Passwords.app", True),
    (
        "com.apple.keychainaccess",
        "Keychain Access",
        "/System/Applications/Utilities/Keychain Access.app",
        True,
    ),
    (
        "com.apple.ScreenSaver.Engine",
        "ScreenSaverEngine",
        "/System/Library/CoreServices/ScreenSaverEngine.app",
        False,
    ),
    (
        "com.apple.SecurityAgent",
        "SecurityAgent",
        "/System/Library/CoreServices/SecurityAgent.app",
        False,
    ),
]


@pytest.mark.parametrize(("bundle", "name", "path", "regular"), _REFUSED)
@pytest.mark.parametrize("form", ["exact", "wrong_case", "name"])
def test_a_refused_app_is_refused_however_it_is_named(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    bundle: str,
    name: str,
    path: str,
    regular: bool,
    form: str,
) -> None:
    owner = FakeApp("test.owner", 3)
    refused = FakeApp(bundle, 5, name=name, path=path, regular=regular)
    mac = FakeMac([owner], owner, installed_apps=[refused])
    driver = _driver(monkeypatch, tmp_path, mac)
    selector = {"exact": bundle, "wrong_case": bundle.swapcase(), "name": name}[form]

    with pytest.raises(DesktopError, match=r"cannot control itself|refused"):
        driver.open(selector, _live)
    assert mac.launches == []
    assert refused.activated == 0


def test_a_copy_outside_the_allowed_folders_is_refused_where_it_was_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    debug = FakeApp(
        "test.editor",
        40,
        name="Editor",
        path="/Users/owner/Library/Developer/Xcode/DerivedData/Editor.app",
    )
    mac = FakeMac([owner], owner, installed_apps=[debug])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match=r"DerivedData/Editor\.app.*outside the folders"):
        driver.open("test.editor", _live)
    assert mac.launches == []


def test_the_allowed_copy_opens_even_when_another_copy_exists_elsewhere(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    debug = FakeApp(
        "test.editor",
        40,
        name="Editor",
        path="/Users/owner/Library/Developer/Xcode/DerivedData/Editor.app",
    )
    installed = FakeApp("test.editor", 41, name="Editor", path="/Applications/Editor.app")
    mac = FakeMac([owner], owner, installed_apps=[debug, installed])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("test.editor", _live) == "test.editor"
    assert mac.launches == [(True, "/Applications/Editor.app")]
    assert mac.front is installed


def test_a_wrong_case_bundle_id_opens_and_reports_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("com.apple.TextEdit", 40, name="TextEdit")
    mac = FakeMac([owner], owner, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)

    assert driver.open("COM.APPLE.TEXTEDIT", _live) == "com.apple.TextEdit"
    assert mac.front is editor


def test_an_ambiguous_name_lists_the_bundle_ids(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    one = FakeApp("test.one.notes", 40, name="Notes", path="/Applications/Notes.app")
    two = FakeApp("test.two.notes", 41, name="Notes", path="/Applications/Notes Two.app")
    mac = FakeMac([owner], owner, installed_apps=[one, two])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match=r"test\.one\.notes.*test\.two\.notes.*bundle ID"):
        driver.open("Notes", _live)
    assert mac.launches == []


def test_a_background_only_app_with_a_matching_name_is_not_chosen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    helper = FakeApp("test.helper", 40, name="Helper", regular=False)
    mac = FakeMac([owner], owner, installed_apps=[helper])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="not a regular Mac app"):
        driver.open("Helper", _live)
    assert mac.launches == []


@pytest.mark.parametrize(
    "failure",
    ["launch_fails", "never_appears", "crashes", "refuses_activation"],
)
def test_a_failed_open_gives_the_owner_their_front_app_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("test.editor", 40, name="Editor", steals_focus=True)
    if failure == "launch_fails":
        editor.launch_fails = True
    elif failure == "never_appears":
        editor.appears = False
    elif failure == "crashes":
        editor.crashes = True
    else:
        editor.steals_focus = False
        editor.raises = False
        editor.reopens = False
    mac = FakeMac([owner], owner, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError):
        driver.open("test.editor", _live)
    assert mac.front is owner
    assert driver.restore_focus() is None


def test_the_activation_fallback_never_relaunches_a_quit_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    # Listed once, then gone: the fallback must not open it again.
    editor = FakeApp("test.editor", 40, raises=False, crashes=True)
    mac = FakeMac([owner, editor], owner)
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match="could not be brought forward"):
        driver.focus("test.editor")
    assert mac.launches == []


def test_a_restore_never_relaunches_the_owners_quit_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("test.editor", 40)
    mac = FakeMac([owner, editor], owner)
    driver = _driver(monkeypatch, tmp_path, mac)
    driver.focus("test.editor")
    mac.running_apps.remove(owner)

    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(DesktopError, match=r"no longer running.*left closed"),
    ):
        driver.restore_focus()
    assert mac.launches == []
    assert "desktop_restore_skipped" in caplog.text


class _RecordingGate:
    def __init__(self) -> None:
        self.targets: list[ToolTarget] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append(target)
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


@pytest.mark.parametrize(
    ("setup", "selector", "message"),
    [
        ("missing", "com.example.Missing", "No installed Mac app has bundle ID"),
        ("ambiguous", "Notes", "More than one Mac app matches"),
        ("refused", "Passwords", "refused app"),
        ("outside", "test.editor", "outside the folders"),
        ("never_appears", "test.editor", "did not start"),
        ("stuck", "test.editor", "could not be brought forward"),
    ],
)
def test_each_open_failure_reaches_the_tool_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, setup: str, selector: str, message: str
) -> None:
    owner = FakeApp("test.owner", 3)
    installed: list[FakeApp] = []
    if setup == "ambiguous":
        installed = [
            FakeApp("test.one.notes", 40, name="Notes", path="/Applications/Notes.app"),
            FakeApp("test.two.notes", 41, name="Notes", path="/Applications/Notes Two.app"),
        ]
    elif setup == "refused":
        installed = [
            FakeApp(
                "com.apple.Passwords",
                40,
                name="Passwords",
                path="/System/Applications/Passwords.app",
            )
        ]
    elif setup == "outside":
        installed = [FakeApp("test.editor", 40, name="Editor", path="/tmp/Editor.app")]
    elif setup == "never_appears":
        installed = [FakeApp("test.editor", 40, name="Editor", appears=False)]
    elif setup == "stuck":
        installed = [FakeApp("test.editor", 40, name="Editor", raises=False, reopens=False)]
    mac = FakeMac([owner], owner, installed_apps=installed)
    driver = _driver(monkeypatch, tmp_path, mac)
    gate = _RecordingGate()

    async def scenario() -> str:
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate, None).registry()
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "open", "app": selector}]}
            )
            assert result.is_error
            return result.text
        finally:
            await service.close()

    assert message in asyncio.run(scenario())
    if setup in {"missing", "ambiguous", "refused", "outside"}:
        # Resolution refused before the gate and before any launch.
        assert gate.targets == []
        assert mac.launches == []


def test_the_gate_sees_the_resolved_bundle_id_for_a_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    editor = FakeApp("com.apple.TextEdit", 40, name="TextEdit")
    mac = FakeMac([owner], owner, installed_apps=[editor])
    driver = _driver(monkeypatch, tmp_path, mac)
    gate = _RecordingGate()

    async def scenario() -> None:
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate, None).registry()
            result = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "open", "app": "textedit"}]}
            )
            # The open step completed; only the look after it cannot run
            # against the fake AX, which is not what this test checks.
            assert "Steps completed: 1" in result.text
        finally:
            await service.close()

    asyncio.run(scenario())
    assert gate.targets == [
        ToolTarget("", "open", name="TextEdit", app_bundle_id="com.apple.TextEdit")
    ]


def test_a_running_copy_outside_the_allowed_folders_is_not_activated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owner = FakeApp("test.owner", 3)
    debug = FakeApp(
        "test.editor",
        40,
        name="Editor",
        path="/Users/owner/Library/Developer/Xcode/DerivedData/Editor.app",
    )
    installed = FakeApp("test.editor", 41, name="Editor", path="/Applications/Editor.app")
    mac = FakeMac([owner, debug], owner, installed_apps=[installed])
    driver = _driver(monkeypatch, tmp_path, mac)

    with pytest.raises(DesktopError, match=r"running from .*DerivedData"):
        driver.open("test.editor", _live)
    assert mac.launches == []
    assert debug.activated == 0
