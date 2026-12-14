"""Unit tests: the fill's failure shapes, on a fake handle.

These pin which step's failure is target-changed, which is
unconfirmed, which is closed, and that the live refusal is read
again between the fill's two steps.
"""

import asyncio
from pathlib import Path
from typing import cast

import pytest
from playwright._impl._errors import TargetClosedError
from playwright.async_api import ElementHandle, FileChooser, FilePayload, Frame, JSHandle, Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.driver import inputs as inputs_module
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.inputs import FileInputs
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserConfig,
    ElementRef,
    UploadRefusal,
    UploadRefusedError,
    UploadReplacedError,
    UploadUnconfirmedError,
)

_FILES: list[FilePayload] = [{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"x"}]
_CLOSED = TargetClosedError("Target page, context or browser has been closed")


def _no_refusal() -> None:
    return None


_NO_REFUSAL: UploadRefusal = _no_refusal


class _Frame:
    """A frame stand-in; only its identity matters to the fill."""


class _Record:
    """The record handle; ``hang`` names the step that never answers."""

    def __init__(
        self,
        reading: bool | Exception | None,
        hang: str | None,
        order: list[str],
    ) -> None:
        self._reading = reading
        self._hang = hang
        self.order = order
        self.disposed = False

    async def evaluate(self, expression: str) -> bool | None:
        self.order.append("read" if "inPage" in expression else "stop")
        if self._hang == "read" and "inPage" in expression:
            await asyncio.Event().wait()
        if isinstance(self._reading, Exception):
            raise self._reading
        return self._reading

    async def dispose(self) -> None:
        self.order.append("dispose")
        if self._hang == "dispose":
            await asyncio.Event().wait()
        self.disposed = True


def _record(reading: bool | Exception | None) -> _Record:
    return _Record(reading, None, [])


class _Handle:
    """An element handle whose steps fail as told.

    ``record`` is what installing the in-page record returns, or
    the error the install raises, or ``"hang"`` for an install
    that never answers. ``order`` records the step sequence.
    """

    def __init__(
        self,
        owner: Exception | None,
        fill: Exception | None,
        record: _Record | Exception | str,
    ) -> None:
        self._owner = owner
        self._fill = fill
        self._record = record
        self.filled = False
        self.order: list[str] = []
        if isinstance(record, _Record):
            record.order = self.order

    async def owner_frame(self) -> Frame:
        if self._owner is not None:
            raise self._owner
        return cast(Frame, _Frame())

    async def evaluate_handle(self, expression: str, expected: list[list[str | int]]) -> JSHandle:
        self.order.append("install")
        assert "addEventListener" in expression and "composedPath" in expression
        # The record matches the fill's own event by name and size.
        assert expected == [["notes.txt", 1]]
        if isinstance(self._record, Exception):
            raise self._record
        if isinstance(self._record, str):
            await asyncio.Event().wait()
        return cast(JSHandle, self._record)

    async def set_input_files(self, files: list[FilePayload], timeout: float) -> None:
        self.order.append("fill")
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
        tmp_path,
        _Handle(None, PlaywrightTimeoutError("Timeout 50ms exceeded."), _record(True)),
        _NO_REFUSAL,
    )
    assert error is not None and not isinstance(error, ApprovalTargetChangedError)
    assert "may already have the files" in str(error)


def test_an_owner_frame_failure_is_target_changed(tmp_path: Path) -> None:
    """Round 7: failing before the fill step means nothing was sent."""
    handle = _Handle(PlaywrightError("frame detached"), None, _record(True))
    error = _fill(tmp_path, handle, _NO_REFUSAL)
    assert isinstance(error, ApprovalTargetChangedError)


def test_a_closed_browser_during_the_fill_is_the_closed_result(tmp_path: Path) -> None:
    """Round 7: a crash read as "page changed"; it is the closed
    result with its navigate hint now. Fails on 49733308:
    ApprovalTargetChangedError. Round 8: the close is a
    TargetClosedError, decided by type, not by its text."""
    for handle in (_Handle(_CLOSED, None, _record(True)), _Handle(None, _CLOSED, _record(True))):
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
                    cast(ElementHandle, _Slow(None, None, _record(True))), _FILES, _NO_REFUSAL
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
    handle = _Handle(None, None, _record(True))
    error = _fill(tmp_path, handle, lambda: "This run has ended. The action was not taken.")
    assert isinstance(error, UploadRefusedError)
    assert "run has ended" in str(error)
    assert not handle.filled
    # The read never ran, so disposing stops the listener itself.
    assert handle.order == ["install", "stop", "dispose"]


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


def test_an_input_out_of_the_page_when_filled_is_not_a_success(tmp_path: Path) -> None:
    """The record reads False: the input was already out of the
    page when the files were given. The result is neither a
    success nor unconfirmed, and it does not say the page lacks
    the files. The record is installed before the fill and read
    after it."""
    record = _record(False)
    handle = _Handle(None, None, record)
    error = _fill(tmp_path, handle, _NO_REFUSAL)
    assert isinstance(error, UploadReplacedError)
    assert "was no longer in the page when the files were given" in str(error)
    assert "if it does not show the files" in str(error)
    assert "did not get" not in str(error)
    assert "again with the input the page shows now" in str(error)
    assert "may already have the files" not in str(error)
    assert handle.filled
    assert handle.order == ["install", "fill", "read", "dispose"]
    assert record.disposed


def test_a_record_that_says_in_page_is_a_success(tmp_path: Path) -> None:
    """The record reads True: the input was in the page when the
    files were given, whatever the page did with it afterwards."""
    handle = _Handle(None, None, _record(True))
    assert _fill(tmp_path, handle, _NO_REFUSAL) is None
    assert handle.order == ["install", "fill", "read", "dispose"]


def test_no_record_or_a_failed_record_read_is_unconfirmed(tmp_path: Path) -> None:
    """No record (the event never reached the listener) and a
    failed read cannot tell whether the page has the files, so
    both are unconfirmed; a closed browser keeps its own result."""
    error = _fill(tmp_path, _Handle(None, None, _record(None)), _NO_REFUSAL)
    assert isinstance(error, UploadUnconfirmedError)
    error = _fill(
        tmp_path, _Handle(None, None, _record(PlaywrightError("frame detached"))), _NO_REFUSAL
    )
    assert isinstance(error, UploadUnconfirmedError)
    error = _fill(tmp_path, _Handle(None, None, _record(_CLOSED)), _NO_REFUSAL)
    assert isinstance(error, BrowserClosedError)


def test_a_record_read_that_never_answers_is_bounded(tmp_path: Path) -> None:
    """The record read is bounded like the other steps: a handle
    whose evaluate never returns ends unconfirmed inside the
    bound instead of holding the call."""
    handle = _Handle(None, None, _Record(True, "read", []))
    with pytest.raises(UploadUnconfirmedError):
        asyncio.run(
            asyncio.wait_for(
                _run_files(tmp_path).fill_file_input(
                    cast(ElementHandle, handle), _FILES, _NO_REFUSAL
                ),
                5,
            )
        )
    assert handle.filled


def test_a_failed_record_install_delivers_nothing(tmp_path: Path) -> None:
    """Installing the record happens before any byte has left, so
    its failure is target-changed, not unconfirmed, and the fill
    never runs; a closed browser keeps its own result."""
    handle = _Handle(None, None, PlaywrightError("frame detached"))
    error = _fill(tmp_path, handle, _NO_REFUSAL)
    assert isinstance(error, ApprovalTargetChangedError)
    assert not handle.filled
    handle = _Handle(None, None, _CLOSED)
    error = _fill(tmp_path, handle, _NO_REFUSAL)
    assert isinstance(error, BrowserClosedError)
    assert not handle.filled


def test_a_record_install_that_never_answers_is_bounded(tmp_path: Path) -> None:
    """The install step is bounded too: a handle whose
    evaluate_handle never returns ends target-changed inside the
    bound, with nothing delivered."""
    handle = _Handle(None, None, "hang")
    with pytest.raises(ApprovalTargetChangedError):
        asyncio.run(
            asyncio.wait_for(
                _run_files(tmp_path).fill_file_input(
                    cast(ElementHandle, handle), _FILES, _NO_REFUSAL
                ),
                5,
            )
        )
    assert not handle.filled


def test_a_record_dispose_that_never_answers_is_bounded(tmp_path: Path) -> None:
    """Releasing the record handle is bounded and changes no
    result: a dispose that never returns still ends in success
    inside the bound."""
    handle = _Handle(None, None, _Record(True, "dispose", []))
    asyncio.run(
        asyncio.wait_for(
            _run_files(tmp_path).fill_file_input(cast(ElementHandle, handle), _FILES, _NO_REFUSAL),
            5,
        )
    )
    assert handle.filled


class _Chooser:
    """A file chooser whose element carries the given record."""

    def __init__(self, record: _Record | Exception | str) -> None:
        self.element = cast(ElementHandle, _Handle(None, None, record))
        self.answered = False

    async def set_files(self, files: list[FilePayload], timeout: float) -> None:
        self.answered = True


def _answer(chooser: _Chooser) -> Exception | None:
    try:
        asyncio.run(FileInputs(50).answer_chooser(cast(FileChooser, chooser), _FILES, _NO_REFUSAL))
    except Exception as error:
        return error
    return None


def test_the_chooser_record_readings(tmp_path: Path) -> None:
    """The chooser path uses the same record: True succeeds, False
    is the replaced result, no record and a failed read are
    unconfirmed, and a closed browser keeps its own result."""
    assert _answer(_Chooser(_record(True))) is None
    error = _answer(_Chooser(_record(False)))
    assert isinstance(error, UploadReplacedError)
    assert "was no longer in the page when the files were given" in str(error)
    assert isinstance(_answer(_Chooser(_record(None))), UploadUnconfirmedError)
    error = _answer(_Chooser(_record(PlaywrightError("frame detached"))))
    assert isinstance(error, UploadUnconfirmedError)
    assert isinstance(_answer(_Chooser(_record(_CLOSED))), BrowserClosedError)


def test_the_chooser_record_bounds_and_install_failure(tmp_path: Path) -> None:
    """On the chooser path the record read is bounded, and an
    install failure before any byte has left is target-changed
    with the chooser never answered."""
    chooser = _Chooser(_Record(True, "read", []))
    with pytest.raises(UploadUnconfirmedError):
        asyncio.run(
            asyncio.wait_for(
                FileInputs(50).answer_chooser(cast(FileChooser, chooser), _FILES, _NO_REFUSAL), 5
            )
        )
    assert chooser.answered
    chooser = _Chooser(PlaywrightError("frame detached"))
    assert isinstance(_answer(chooser), ApprovalTargetChangedError)
    assert not chooser.answered
