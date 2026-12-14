"""Unit tests: the in-page record is installed before the refusal is read.

The live refusal is the last check before the files are given. A
refusal read before the install would leave the install's round
trip between that check and the fill, and a take-over during it
would still deliver the files. Here the owner takes over during
the install: the refusal answers only once the install has run.
"""

import asyncio
from typing import cast

from playwright.async_api import ElementHandle, FileChooser, FilePayload, Frame, JSHandle

from maxd.browser.driver.inputs import FileInputs
from maxd.browser.driver.types import UploadRefusedError

_FILES: list[FilePayload] = [{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"x"}]
_REFUSED = "The owner took over this run."


class _Frame:
    """A frame stand-in; only its identity matters to the fill."""


class _Record:
    """The record handle; the fill must not read it after a refusal."""

    def __init__(self, order: list[str]) -> None:
        self._order = order

    async def evaluate(self, expression: str) -> bool:
        self._order.append("read" if "inPage" in expression else "stop")
        return True

    async def dispose(self) -> None:
        self._order.append("dispose")


class _Handle:
    """An element handle that notes each step in ``order``."""

    def __init__(self, order: list[str]) -> None:
        self._order = order
        self.filled = False

    async def owner_frame(self) -> Frame:
        return cast(Frame, _Frame())

    async def evaluate_handle(self, expression: str, expected: list[list[str | int]]) -> JSHandle:
        assert expected == [["notes.txt", 1]]
        self._order.append("install")
        return cast(JSHandle, _Record(self._order))

    async def set_input_files(self, files: list[FilePayload], timeout: float) -> None:
        self._order.append("fill")
        self.filled = True


class _Chooser:
    """A file chooser on a handle that notes each step in ``order``."""

    def __init__(self, order: list[str]) -> None:
        self._order = order
        self.element = cast(ElementHandle, _Handle(order))
        self.answered = False

    async def set_files(self, files: list[FilePayload], timeout: float) -> None:
        self._order.append("fill")
        self.answered = True


def _refused_once_installed(order: list[str]) -> str | None:
    return _REFUSED if "install" in order else None


def test_a_take_over_during_the_install_delivers_nothing_to_the_input() -> None:
    """The refusal is read after the install, so a take-over
    during the install's round trip is seen: the input is never
    filled, the record is never read, and disposing stops its
    listener before releasing the handle."""
    order: list[str] = []
    handle = _Handle(order)
    error: Exception | None = None
    try:
        asyncio.run(
            FileInputs(50).fill_file_input(
                cast(ElementHandle, handle), _FILES, lambda: _refused_once_installed(order)
            )
        )
    except UploadRefusedError as refused:
        error = refused
    assert error is not None and _REFUSED in str(error)
    assert not handle.filled
    assert order == ["install", "stop", "dispose"]


def test_a_take_over_during_the_install_leaves_the_chooser_unanswered() -> None:
    """The same on the chooser path: the chooser is never
    answered."""
    order: list[str] = []
    chooser = _Chooser(order)
    error: Exception | None = None
    try:
        asyncio.run(
            FileInputs(50).answer_chooser(
                cast(FileChooser, chooser), _FILES, lambda: _refused_once_installed(order)
            )
        )
    except UploadRefusedError as refused:
        error = refused
    assert error is not None and _REFUSED in str(error)
    assert not chooser.answered
    assert order == ["install", "stop", "dispose"]
