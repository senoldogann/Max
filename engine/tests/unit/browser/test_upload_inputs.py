"""Unit tests: the fill's failure shapes, on a fake handle (task 327 rounds 7, 8).

The integration tests prove the busy-frame and blocking-change
scenarios on real Chromium; these pin which step's failure is
target-changed, which is unconfirmed, which is closed, and that the
live refusal is read again between the fill's two steps.
"""

import asyncio
from pathlib import Path
from typing import cast

import pytest
from playwright._impl._errors import TargetClosedError
from playwright.async_api import ElementHandle, FilePayload, Frame, Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.driver import inputs as inputs_module
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserConfig,
    ElementRef,
    UploadRefusal,
    UploadRefusedError,
)

_FILES: list[FilePayload] = [{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"x"}]
_CLOSED = TargetClosedError("Target page, context or browser has been closed")


def _no_refusal() -> None:
    return None


_NO_REFUSAL: UploadRefusal = _no_refusal


class _Frame:
    """A frame stand-in; only its identity matters to the fill."""


class _Handle:
    """An element handle whose steps fail as told."""

    def __init__(self, owner: Exception | None, fill: Exception | None) -> None:
        self._owner = owner
        self._fill = fill
        self.filled = False

    async def owner_frame(self) -> Frame:
        if self._owner is not None:
            raise self._owner
        return cast(Frame, _Frame())

    async def set_input_files(self, files: list[FilePayload], timeout: float) -> None:
        if self._fill is not None:
            raise self._fill
        self.filled = True


def _run_files(tmp_path: Path) -> RunFiles:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", action_timeout_ms=50)
    return RunFiles(config, lambda run_id, note: None)


def _fill(tmp_path: Path, handle: _Handle, refusal: UploadRefusal) -> Exception | None:
    try:
        asyncio.run(
            _run_files(tmp_path).fill_file_input(cast(ElementHandle, handle), _FILES, refusal)
        )
    except Exception as error:
        return error
    return None


def test_a_fill_step_timeout_is_unconfirmed_not_target_changed(tmp_path: Path) -> None:
    """Round 7: the bytes may have left, so the result must not say
    the page changed and nothing was uploaded. Fails on 49733308:
    ApprovalTargetChangedError."""
    error = _fill(
        tmp_path, _Handle(None, PlaywrightTimeoutError("Timeout 50ms exceeded.")), _NO_REFUSAL
    )
    assert error is not None and not isinstance(error, ApprovalTargetChangedError)
    assert "may already have the files" in str(error)


def test_an_owner_frame_failure_is_target_changed(tmp_path: Path) -> None:
    """Round 7: failing before the fill step means nothing was sent."""
    error = _fill(tmp_path, _Handle(PlaywrightError("frame detached"), None), _NO_REFUSAL)
    assert isinstance(error, ApprovalTargetChangedError)


def test_a_closed_browser_during_the_fill_is_the_closed_result(tmp_path: Path) -> None:
    """Round 7: a crash read as "page changed"; it is the closed
    result with its navigate hint now. Fails on 49733308:
    ApprovalTargetChangedError. Round 8: the close is a
    TargetClosedError, decided by type, not by its text."""
    for handle in (_Handle(_CLOSED, None), _Handle(None, _CLOSED)):
        error = _fill(tmp_path, handle, _NO_REFUSAL)
        assert error is not None and not isinstance(error, ApprovalTargetChangedError)
        assert "browser closed" in str(error) and "browser_navigate" in str(error)


def test_a_slow_owner_frame_is_bounded(tmp_path: Path) -> None:
    """Round 7 item 1 at unit scale: owner_frame is awaited under the
    action timeout, so a frame that never answers ends the fill as
    target-changed instead of holding it. Fails on 49733308: the
    fill waits for owner_frame inside set_input_files, which this
    fake never reaches, and delivers."""

    class _Slow(_Handle):
        async def owner_frame(self) -> Frame:
            await asyncio.sleep(10)
            return cast(Frame, _Frame())

    with pytest.raises(ApprovalTargetChangedError):
        asyncio.run(
            asyncio.wait_for(
                _run_files(tmp_path).fill_file_input(
                    cast(ElementHandle, _Slow(None, None)), _FILES, _NO_REFUSAL
                ),
                5,
            )
        )


def test_a_refusal_between_the_fill_steps_delivers_nothing(tmp_path: Path) -> None:
    """The bug (task 327 round 8, proved by probe): a take-over
    during the bounded owner_frame step still delivered, because
    nothing read the live refusal again after that step. The refusal
    is read between the steps now. Fails on 98631ed8: the fill has
    no refusal to read and the file is delivered."""
    handle = _Handle(None, None)
    error = _fill(tmp_path, handle, lambda: "This run has ended. The action was not taken.")
    assert isinstance(error, UploadRefusedError)
    assert "run has ended" in str(error)
    assert not handle.filled


def test_a_closed_browser_during_capture_is_the_closed_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 8): a browser closed during the ref
    path's capture read as "could not be read", without the closed
    hint. Both capture steps map it now. Fails on 98631ed8:
    BrowserDriverError "could not be read" / "has no page URL"."""

    async def closed_resolve(
        page: Page, ref: str, issued: dict[str, ElementRef], timeout_ms: int
    ) -> object:
        raise _CLOSED

    monkeypatch.setattr(inputs_module, "resolve_ref", closed_resolve)
    with pytest.raises(BrowserClosedError, match="browser_navigate"):
        asyncio.run(
            _run_files(tmp_path).input_frame(
                cast(Page, object()), "e1", ElementRef("button", "Attachment")
            )
        )


def test_a_closed_browser_at_the_recheck_url_read_is_the_closed_result(
    tmp_path: Path,
) -> None:
    """The bug (task 327 round 8): a browser closed while the gate
    waited made the recheck's current_url read fail as a plain
    page-changed, without the closed hint. Fails on 98631ed8:
    BrowserDriverError "closed or has not started", no hint, and
    the recheck turned it into the page-changed result."""
    session = ChromeSession(BrowserConfig(tmp_path / "profile", tmp_path / "runs"))
    with pytest.raises(BrowserClosedError, match="browser_navigate"):
        asyncio.run(session.current_url("run-1"))
