"""Unit tests: the fill's two failure shapes, on a fake handle (task 327 round 7).

The integration tests prove the busy-frame and blocking-change
scenarios on real Chromium; these pin which step's failure is
target-changed, which is unconfirmed, and which is closed.
"""

import asyncio
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import ElementHandle, FilePayload
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.types import ApprovalTargetChangedError, BrowserConfig

_FILES: list[FilePayload] = [{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"x"}]
_CLOSED = "Target page, context or browser has been closed"


class _Handle:
    """An element handle whose steps fail as told."""

    def __init__(self, owner: BaseException | None, fill: BaseException | None) -> None:
        self._owner = owner
        self._fill = fill

    async def owner_frame(self) -> object:
        if self._owner is not None:
            raise self._owner
        return object()

    async def set_input_files(self, files: list[FilePayload], timeout: float) -> None:
        if self._fill is not None:
            raise self._fill


def _fill(tmp_path: Path, handle: _Handle) -> BaseException | None:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", action_timeout_ms=50)
    run_files = RunFiles(config, lambda run_id, note: None)
    try:
        asyncio.run(run_files.fill_file_input(cast(ElementHandle, handle), _FILES))
    except BaseException as error:
        return error
    return None


def test_a_fill_step_timeout_is_unconfirmed_not_target_changed(tmp_path: Path) -> None:
    """Round 7: the bytes may have left, so the result must not say
    the page changed and nothing was uploaded. Fails on 49733308:
    ApprovalTargetChangedError."""
    error = _fill(tmp_path, _Handle(None, PlaywrightTimeoutError("Timeout 50ms exceeded.")))
    assert error is not None and not isinstance(error, ApprovalTargetChangedError)
    assert "may already have the files" in str(error)


def test_an_owner_frame_failure_is_target_changed(tmp_path: Path) -> None:
    """Round 7: failing before the fill step means nothing was sent."""
    error = _fill(tmp_path, _Handle(PlaywrightError("frame detached"), None))
    assert isinstance(error, ApprovalTargetChangedError)


def test_a_closed_browser_during_the_fill_is_the_closed_result(tmp_path: Path) -> None:
    """Round 7: a crash read as "page changed"; it is the closed
    result with its navigate hint now. Fails on 49733308:
    ApprovalTargetChangedError."""
    for handle in (
        _Handle(PlaywrightError(_CLOSED), None),
        _Handle(None, PlaywrightError(_CLOSED)),
    ):
        error = _fill(tmp_path, handle)
        assert error is not None and not isinstance(error, ApprovalTargetChangedError)
        assert "browser closed" in str(error) and "browser_navigate" in str(error)


def test_a_slow_owner_frame_is_bounded(tmp_path: Path) -> None:
    """Round 7 item 1 at unit scale: owner_frame is awaited under the
    action timeout, so a frame that never answers ends the fill as
    target-changed instead of holding it. Fails on 49733308: the
    fill waits for owner_frame inside set_input_files, which this
    fake never reaches, and delivers."""

    class _Slow(_Handle):
        async def owner_frame(self) -> object:
            await asyncio.sleep(10)
            return object()

    with pytest.raises(ApprovalTargetChangedError):
        config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", action_timeout_ms=50)
        run_files = RunFiles(config, lambda run_id, note: None)
        asyncio.run(
            asyncio.wait_for(
                run_files.fill_file_input(cast(ElementHandle, _Slow(None, None)), _FILES), 5
            )
        )
