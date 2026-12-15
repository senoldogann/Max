"""DesktopService/MacDriver close and config readiness (task 609 review)."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from time import monotonic

import pytest

from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import (
    DesktopError,
    DesktopService,
    PreparedControl,
    ResolvedApp,
    Snapshot,
)
from maxd.desktop.view import AxNode


class Driver:
    def __init__(self, *, with_close: bool = True) -> None:
        self.closed = 0
        if not with_close:
            self.close = None  # type: ignore[method-assign]

    def identify(self, app: str | None) -> str:
        return app or "test.editor"

    def resolve_open(self, app: str) -> ResolvedApp:
        return ResolvedApp(app, app)

    def window_key(self, app: str | None) -> int | None:
        return 42

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title="Send"), False)

    def focus(self, app: str) -> str:
        return app

    def open(self, app: str, live: Callable[[], bool]) -> str:
        return app

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("unused")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("unused")

    def close(self) -> None:
        self.closed += 1


def test_service_close_closes_the_driver_once() -> None:
    """Task 609 review finding 10: DesktopService.close leaked the driver."""

    async def scenario() -> None:
        driver = Driver()
        service = DesktopService(driver, monotonic)
        await service.close()
        await service.close()
        assert driver.closed == 1

    asyncio.run(scenario())


def test_service_close_tolerates_a_driver_without_close() -> None:
    async def scenario() -> None:
        service = DesktopService(Driver(with_close=False), monotonic)
        await service.close()
        await service.close()

    asyncio.run(scenario())


def test_mac_driver_close_closes_input_paths_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 609 review finding 10: MacDriver.close -> paths.close, idempotent."""
    monkeypatch.delenv("MAX_DESKTOP_AWAY_AFTER_SECONDS", raising=False)
    monkeypatch.delenv("MAX_DESKTOP_BACKGROUND_DRIVER", raising=False)
    monkeypatch.delenv("MAX_DESKTOP_CUA_DRIVER_PATH", raising=False)
    driver = MacDriver(tmp_path)
    closed: list[bool] = []
    monkeypatch.setattr(driver.paths, "close", lambda: closed.append(True), raising=False)
    driver.close()
    driver.close()
    assert closed == [True]


def test_restore_focus_stops_the_driver_serve_socket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 609 review finding 17: the serve socket stops after each batch,
    even when no focus was taken and nothing is restored."""
    for name in (
        "MAX_DESKTOP_AWAY_AFTER_SECONDS",
        "MAX_DESKTOP_BACKGROUND_DRIVER",
        "MAX_DESKTOP_CUA_DRIVER_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    driver = MacDriver(tmp_path)
    ended: list[bool] = []
    monkeypatch.setattr(driver.paths, "end_batch", lambda: ended.append(True), raising=False)
    assert driver.restore_focus() is None
    assert ended == [True]


def test_bad_env_value_is_readiness_not_a_construction_crash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 609 review finding 14: a bad env value took the daemon down."""
    monkeypatch.setenv("MAX_DESKTOP_AWAY_AFTER_SECONDS", "ten")
    driver = MacDriver(tmp_path)  # must not raise
    with pytest.raises(DesktopError, match="MAX_DESKTOP_AWAY_AFTER_SECONDS"):
        driver.check_ready()
    # The raw value is not echoed back.
    try:
        driver.check_ready()
    except DesktopError as error:
        assert "ten" not in str(error)


def test_config_error_field_is_reported_through_readiness(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Finding 14: a config error field surfaces the same way."""
    for name in (
        "MAX_DESKTOP_AWAY_AFTER_SECONDS",
        "MAX_DESKTOP_BACKGROUND_DRIVER",
        "MAX_DESKTOP_CUA_DRIVER_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    driver = MacDriver(tmp_path)
    driver.check_ready()  # clean config is ready
    driver.paths.config = replace(
        driver.paths.config,
        error="MAX_DESKTOP_BACKGROUND_DRIVER must be off or auto; got 'sometimes'",
    )
    with pytest.raises(DesktopError, match="MAX_DESKTOP_BACKGROUND_DRIVER"):
        driver.check_ready()
