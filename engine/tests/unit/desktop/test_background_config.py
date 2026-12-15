"""Unit tests: background config and driver lifecycle (task 609)."""

from pathlib import Path

import pytest
from test_background_harness import CuaStub, PathsDesk

from maxd.desktop.background import config_from_env
from maxd.desktop.cua import NoDriver
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError


def test_background_env_defaults_are_sane() -> None:
    config = config_from_env({})
    assert config.away_after_s == 600 and config.mode == "auto" and config.error is None
    config = config_from_env(
        {
            "MAX_DESKTOP_AWAY_AFTER_SECONDS": "120",
            "MAX_DESKTOP_BACKGROUND_DRIVER": "off",
            "MAX_DESKTOP_CUA_DRIVER_PATH": "/tmp/cua-driver",
        }
    )
    assert config.away_after_s == 120 and config.mode == "off" and config.error is None
    assert str(config.cua_path) == "/tmp/cua-driver"


@pytest.mark.parametrize("value", ["ten", "-1", "1.5", "", "²", "٦٠٠", "9" * 20])
def test_bad_away_value_never_raises_and_is_reported(value: str) -> None:
    """Review finding 14: `ten` took the daemon down in the constructor;
    isdigit() accepted superscripts and Arabic-Indic digits."""
    config = config_from_env({"MAX_DESKTOP_AWAY_AFTER_SECONDS": value})
    assert config.away_after_s == 600
    assert config.error is not None and "MAX_DESKTOP_AWAY_AFTER_SECONDS" in config.error


@pytest.mark.parametrize("value", ["0", "1", "59"])
def test_away_value_has_a_floor(value: str) -> None:
    """Review finding 14: 0 meant always away, real pointer always taken."""
    config = config_from_env({"MAX_DESKTOP_AWAY_AFTER_SECONDS": value})
    assert config.away_after_s == 60
    assert config.error is not None and "MAX_DESKTOP_AWAY_AFTER_SECONDS" in config.error


def test_bad_mode_and_path_never_raise_and_fail_closed() -> None:
    """Review finding 14: a bad value is reported, never a startup crash."""
    config = config_from_env({"MAX_DESKTOP_BACKGROUND_DRIVER": "sometimes"})
    assert config.mode == "off"
    assert config.error is not None and "MAX_DESKTOP_BACKGROUND_DRIVER" in config.error
    config = config_from_env({"MAX_DESKTOP_CUA_DRIVER_PATH": " "})
    assert config.cua_path.name == "cua-driver"
    assert config.error is not None and "MAX_DESKTOP_CUA_DRIVER_PATH" in config.error


def test_mac_driver_starts_with_a_bad_env_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 14: config_from_env runs in the MacDriver constructor."""
    monkeypatch.setenv("MAX_DESKTOP_AWAY_AFTER_SECONDS", "ten")
    driver = MacDriver(tmp_path)
    assert driver.paths.config.error is not None


def test_background_driver_off_never_resolves_cua(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("MAX_DESKTOP_BACKGROUND_DRIVER", "off")
    desk = PathsDesk(monkeypatch, tmp_path, away=False)

    def resolver() -> NoDriver:
        raise AssertionError("off must not resolve the driver")

    desk.driver.paths.resolver = resolver
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "background driver off" in note


def test_no_driver_answer_is_rechecked_after_a_minute(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = PathsDesk(monkeypatch, tmp_path, away=False)
    answers: list[NoDriver] = [NoDriver("not installed"), NoDriver("still not")]
    desk.driver.paths.resolver = lambda: answers.pop(0)
    now = [100.0]
    desk.driver.paths.clock = lambda: now[0]
    first = desk.act(Step(action="click", ref="a1"))
    now[0] = 130.0
    second = desk.act(Step(action="click", ref="a1"))
    now[0] = 200.0
    third = desk.act(Step(action="click", ref="a1"))
    assert first is not None and "not installed" in first
    assert second is not None and "not installed" in second
    assert third is not None and "still not" in third


def test_failed_driver_start_is_cached_for_a_minute(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 9: every step re-paid codesign and the start timeout."""
    desk = PathsDesk(monkeypatch, tmp_path, away=False)
    starts = [0]
    now = [100.0]
    desk.driver.paths.clock = lambda: now[0]

    def resolver() -> CuaStub:
        starts[0] += 1
        raise DesktopError("cua-driver could not start: boom")

    desk.driver.paths.resolver = resolver
    first = desk.act(Step(action="click", ref="a1"))
    now[0] = 130.0
    second = desk.act(Step(action="click", ref="a1"))
    assert starts[0] == 1  # second step inside the window does not re-run start
    assert first is not None and first.startswith("Path: pid")
    assert second is not None and "could not start" in second
    now[0] = 200.0
    desk.act(Step(action="click", ref="a1"))
    assert starts[0] == 2  # rechecked after the minute


def test_end_batch_keeps_the_no_driver_cache_until_the_recheck(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Attacker review finding 9: end_batch runs after every batch, so
    clearing the NoDriver cache there re-paid the failed start (codesign,
    manifest, start timeout) on every single-step batch."""
    desk = PathsDesk(monkeypatch, tmp_path, away=False)
    starts = [0]
    now = [100.0]
    desk.driver.paths.clock = lambda: now[0]

    def resolver() -> CuaStub:
        starts[0] += 1
        raise DesktopError("cua-driver could not start: boom")

    desk.driver.paths.resolver = resolver
    desk.act(Step(action="click", ref="a1"))
    desk.driver.paths.end_batch()
    now[0] = 105.0
    desk.act(Step(action="click", ref="a1"))
    assert starts[0] == 1  # +5 s: the cached failure survives end_batch
    desk.driver.paths.end_batch()
    now[0] = 161.0
    desk.act(Step(action="click", ref="a1"))
    assert starts[0] == 2  # +61 s: rechecked
    desk.driver.paths.close()
    now[0] = 162.0
    desk.act(Step(action="click", ref="a1"))
    assert starts[0] == 3  # close() still clears everything


def test_dead_driver_is_closed_before_resolving_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 10: a dead driver was dropped, leaking its proxy
    process and /tmp/maxcua.* folder."""
    dead, fresh = CuaStub(), CuaStub()
    dead.alive = False
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=dead, away=False)
    desk.driver.paths.resolver = lambda: fresh
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: cua")
    assert dead.close_calls == 1


def test_paths_close_closes_the_driver_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 10: DesktopService.close needs a paths.close()."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    desk.driver.paths.close()
    desk.driver.paths.close()
    assert cua.close_calls == 1
    assert desk.driver.paths.cua_state is None


def test_end_batch_stops_serve_so_the_socket_does_not_linger(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 17: the serve socket lets any same-user process
    drive apps while the driver lives; stop it after each batch."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    desk.driver.paths.end_batch()
    assert cua.stop_serve_calls == 1
    assert cua.close_calls == 0
    # Unusable after stop_serve: the next step resolves a fresh driver.
    assert desk.driver.paths.cua_state is None
