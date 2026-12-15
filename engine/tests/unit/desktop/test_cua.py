"""Unit tests: cua-driver builders, parsers and the binary check (task 609).

The check runs through an injected runner, so Linux tests never exec
codesign or the driver.
"""

import json
import subprocess
from pathlib import Path

import pytest

from maxd.desktop.cua import (
    INSTALL_COMMAND,
    PINNED_VERSION,
    TEAM_ID,
    Arguments,
    CuaResult,
    CuaUnavailable,
    NoDriver,
    capture_args,
    child_env,
    chunks_of,
    click_args,
    cua_key,
    driver_or_why,
    find_binary,
    frame_of,
    key_args,
    notches_of,
    pixel_of,
    refusal_of,
    result_of,
    scroll_args,
    session_ended,
    team_of,
    type_args,
    version_of,
)
from maxd.desktop.service import DesktopError


def test_install_command_is_the_pinned_one() -> None:
    assert INSTALL_COMMAND == (
        "curl -fsSL https://cua.ai/driver/install.sh | "
        "CUA_DRIVER_RS_VERSION=0.28.2 bash -s -- --no-connect --no-test"
    )


def test_builders_are_exact() -> None:
    assert capture_args(7, 42, 800.0, 600.0, "/tmp/w.png") == {
        "pid": 7,
        "window_id": 42,
        "include_accessibility_tree": False,
        "max_dimension": 800,
        "screenshot_out_file": "/tmp/w.png",
        "session": "max",
    }
    assert click_args(7, 42, 10, 20) == {
        "pid": 7, "window_id": 42, "x": 10, "y": 20, "button": "left",
        "count": 1, "delivery_mode": "background", "session": "max",
    }  # fmt: skip
    assert type_args(7, 42, "hi") == {
        "pid": 7, "window_id": 42, "text": "hi",
        "delivery_mode": "background", "session": "max",
    }  # fmt: skip
    assert key_args(7, 42, "s", ("cmd",)) == {
        "pid": 7, "window_id": 42, "key": "s", "modifiers": ["cmd"],
        "delivery_mode": "background", "session": "max",
    }  # fmt: skip
    assert scroll_args(7, 42, 10, 20, -200) == {
        "pid": 7, "window_id": 42, "x": 10, "y": 20, "direction": "down",
        "amount": 10, "by": "line", "delivery_mode": "background",
        "session": "max",
    }  # fmt: skip
    assert scroll_args(7, 42, 10, 20, 40)["direction"] == "up"


def test_notches_and_chunks() -> None:
    assert notches_of(0) == 1
    assert notches_of(9) == 1
    assert notches_of(30) == 2
    assert notches_of(1200) == 50
    assert chunks_of("abcdef", 2) == ["ab", "cd", "ef"]
    assert chunks_of("") == []
    assert [len(c) for c in chunks_of("x" * 250)] == [100, 100, 50]


def test_frame_and_pixel() -> None:
    frame = frame_of(
        {
            "window_bounds": {"x": 100, "y": 50, "width": 800, "height": 600},
            "screenshot_width": 1600,
        }
    )
    assert frame.bounds == (100.0, 50.0, 800.0, 600.0)
    assert frame.width_px == 1600
    assert pixel_of((500.0, 350.0), frame) == (800, 600)
    with pytest.raises(DesktopError, match="outside"):
        pixel_of((50.0, 350.0), frame)
    with pytest.raises(DesktopError, match="no pixel frame"):
        frame_of({})
    with pytest.raises(DesktopError, match="without bounds"):
        frame_of({"window_bounds": {"x": 0}, "screenshot_width": 10})


def test_result_version_team_and_session_parsers() -> None:
    payload = {
        "content": [{"text": " refused  thing "}],
        "structuredContent": {"route": "ax", "effect": "refused", "code": "ambiguous"},
        "isError": True,
    }
    assert result_of(payload) == ("refused thing", "ax", "refused", "ambiguous")
    assert result_of({}) == ("", None, None, None)
    assert version_of(json.dumps({"binary_version": PINNED_VERSION})) == PINNED_VERSION
    with pytest.raises(CuaUnavailable):
        version_of("not json")
    with pytest.raises(CuaUnavailable):
        version_of("{}")
    assert team_of(f"Executable=/x\nTeamIdentifier={TEAM_ID}\n") == TEAM_ID
    assert team_of("TeamIdentifier=not set\n") is None
    assert team_of("nothing") is None
    assert session_ended("session 'max' has ended; start it again")
    assert not session_ended("session 'dot' has ended")


def test_refusal_signer_first_and_install_command_only_for_version() -> None:
    assert refusal_of(TEAM_ID, PINNED_VERSION) is None
    wrong_signer = refusal_of("OTHERTEAM1", "0.0.1")
    assert wrong_signer is not None and "not signed by Cua AI" in wrong_signer
    assert INSTALL_COMMAND not in wrong_signer
    assert refusal_of(None, None) is not None
    wrong_version = refusal_of(TEAM_ID, "0.0.1")
    assert wrong_version is not None and INSTALL_COMMAND in wrong_version


def test_cua_key_vocabulary() -> None:
    assert cua_key("cmd+s") == ("s", ("cmd",))
    assert cua_key("opt+return") == ("return", ("alt",))
    assert cua_key("backspace") == ("delete", ())
    assert cua_key("delete") is None  # forward delete is not named
    assert cua_key("cmd+=") is None
    assert cua_key("fn+s") is None


def test_child_env_drops_secrets_and_max_vars() -> None:
    env = child_env(
        {
            "PATH": "/usr/bin",
            "MAX_DATA_DIR": "/secret-place",
            "SOME_API_KEY": "shh",
            "HOME": "/Users/owner",
        }
    )
    assert env["PATH"] == "/usr/bin"
    assert env["HOME"] == "/Users/owner"
    assert "MAX_DATA_DIR" not in env
    assert "SOME_API_KEY" not in env
    assert env["CUA_DRIVER_EMBEDDED"] == "1"
    assert env["CUA_DRIVER_RS_TELEMETRY_ENABLED"] == "false"
    assert env["CUA_DRIVER_RS_UPDATE_CHECK"] == "0"


class _Runner:
    """Fake check runner: answers codesign and manifest from a script."""

    def __init__(self, team: str | None, version: str, verify_ok: bool = True) -> None:
        self.team, self.version, self.verify_ok = team, version, verify_ok
        self.commands: list[list[str]] = []

    def __call__(
        self, command: list[str], timeout_s: float, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if command[1:3] == ["--verify", "--strict"]:
            return subprocess.CompletedProcess(command, 0 if self.verify_ok else 1, "", "")
        if command[1] == "-dv":
            return subprocess.CompletedProcess(
                command, 0, "", f"TeamIdentifier={self.team or 'not set'}\n"
            )
        assert command[1] == "manifest"
        assert env is not None and env["CUA_DRIVER_EMBEDDED"] == "1"
        return subprocess.CompletedProcess(
            command, 0, json.dumps({"binary_version": self.version}), ""
        )


def _binary(tmp_path: Path) -> Path:
    path = tmp_path / "CuaDriver.app" / "Contents" / "MacOS" / "cua-driver"
    path.parent.mkdir(parents=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_find_binary_checks_signature_before_executing(tmp_path: Path) -> None:
    path = _binary(tmp_path)
    runner = _Runner(TEAM_ID, PINNED_VERSION)
    assert find_binary(path, runner) == (PINNED_VERSION, TEAM_ID)
    # codesign verifies the .app bundle, then -dv, then the manifest runs.
    assert runner.commands[0][:3] == ["/usr/bin/codesign", "--verify", "--strict"]
    assert runner.commands[0][3].endswith("CuaDriver.app")
    assert runner.commands[1][1] == "-dv"
    assert runner.commands[2] == [str(path), "manifest"]


def test_find_binary_never_runs_a_wrong_signer(tmp_path: Path) -> None:
    path = _binary(tmp_path)
    runner = _Runner("OTHERTEAM1", PINNED_VERSION)
    assert find_binary(path, runner) == (None, "OTHERTEAM1")
    assert all(command[1] != "manifest" for command in runner.commands)
    runner = _Runner(TEAM_ID, PINNED_VERSION, verify_ok=False)
    assert find_binary(path, runner) == (None, None)
    assert len(runner.commands) == 1


def test_find_binary_missing_names_the_install_command(tmp_path: Path) -> None:
    with pytest.raises(CuaUnavailable) as caught:
        find_binary(tmp_path / "nope", _Runner(TEAM_ID, PINNED_VERSION))
    assert INSTALL_COMMAND in caught.value.reason


def test_driver_or_why_missing_is_no_driver_with_command(tmp_path: Path) -> None:
    result = driver_or_why(tmp_path / "nope", _Runner(TEAM_ID, PINNED_VERSION))
    assert isinstance(result, NoDriver)
    assert INSTALL_COMMAND in result.reason


def test_driver_or_why_wrong_version_and_uncheckable(tmp_path: Path) -> None:
    path = _binary(tmp_path)
    result = driver_or_why(path, _Runner(TEAM_ID, "0.0.1"))
    assert isinstance(result, NoDriver) and INSTALL_COMMAND in result.reason
    result = driver_or_why(path, _Runner("OTHERTEAM1", PINNED_VERSION))
    assert isinstance(result, NoDriver) and INSTALL_COMMAND not in result.reason

    def boom(
        command: list[str], timeout_s: float, env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        raise OSError("codesign gone")

    result = driver_or_why(path, boom)
    assert isinstance(result, NoDriver) and "could not be checked" in result.reason


def test_driver_or_why_starts_a_good_driver_and_start_failure_raises(
    tmp_path: Path,
) -> None:
    path = _binary(tmp_path)
    started: list[Path] = []

    class _FakeDriver:
        def call(self, tool: str, arguments: Arguments) -> CuaResult:
            raise AssertionError

    def factory(binary: Path) -> _FakeDriver:
        started.append(binary)
        return _FakeDriver()

    result = driver_or_why(path, _Runner(TEAM_ID, PINNED_VERSION), factory)
    assert isinstance(result, _FakeDriver)
    assert started == [path]

    def failing(binary: Path) -> _FakeDriver:
        raise DesktopError("could not start")

    with pytest.raises(DesktopError, match="could not start"):
        driver_or_why(path, _Runner(TEAM_ID, PINNED_VERSION), failing)
