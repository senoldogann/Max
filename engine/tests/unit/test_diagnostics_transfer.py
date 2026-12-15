"""Task 658: one diagnostic export owns its slot through preparation and ASGI send."""

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from io import FileIO
from pathlib import Path
from threading import Event

import pytest
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import Response
from starlette.types import Message, Scope

from maxd.diagnostics.download_files import BUNDLE_DIRECTORY, stage_download
from maxd.diagnostics.transfer import DiagnosticsTransfers

_SCOPE: Scope = {"type": "http", "asgi": {"spec_version": "2.4"}}


async def _receive() -> Message:
    return {"type": "http.disconnect"}


async def _messages(response: Response) -> list[Message]:
    messages: list[Message] = []

    async def send(message: Message) -> None:
        messages.append(message)

    await response(_SCOPE, _receive, send)
    return messages


def test_a_failed_send_removes_the_file_and_releases_the_slot(tmp_path: Path) -> None:
    transfers = DiagnosticsTransfers(tmp_path)

    async def scenario() -> None:
        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                waiting = await _messages(transfers.response(lambda: b"another"))
                assert waiting[0]["status"] == 409
                assert b"diagnostic_export_busy" in waiting[1]["body"]
            else:
                raise OSError("receiver went away")

        with pytest.raises(ClientDisconnect):
            await transfers.response(lambda: b"zip")(_SCOPE, _receive, send)
        assert not list((tmp_path / BUNDLE_DIRECTORY).iterdir())
        recovered = await _messages(transfers.response(lambda: b"next zip"))
        assert recovered[0]["status"] == 200 and recovered[1]["body"] == b"next zip"
        assert not list((tmp_path / BUNDLE_DIRECTORY).iterdir())

    asyncio.run(scenario())


def test_cancellation_keeps_slot_until_a_preparing_worker_is_cleaned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transfers = DiagnosticsTransfers(tmp_path)

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        started, cleaned = asyncio.Event(), asyncio.Event()
        allowed = Event()

        @contextmanager
        def observed_stage(data_dir: Path, data: bytes) -> Generator[FileIO]:
            try:
                with stage_download(data_dir, data) as file:
                    yield file
            finally:
                loop.call_soon_threadsafe(cleaned.set)

        monkeypatch.setattr("maxd.diagnostics.transfer.stage_download", observed_stage)

        def prepare() -> bytes:
            loop.call_soon_threadsafe(started.set)
            if not allowed.wait(timeout=10):
                raise TimeoutError("test did not release the bundle worker")
            return b"zip"

        exporting = asyncio.create_task(_messages(transfers.response(prepare)))
        try:
            await asyncio.wait_for(started.wait(), timeout=10)
            exporting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await exporting
            busy = await _messages(transfers.response(lambda: b"too soon"))
            assert busy[0]["status"] == 409
        finally:
            allowed.set()
        await asyncio.wait_for(cleaned.wait(), timeout=10)
        assert not list((tmp_path / BUNDLE_DIRECTORY).iterdir())
        recovered = await _messages(transfers.response(lambda: b"another zip"))
        assert recovered[0]["status"] == 200

    asyncio.run(scenario())


def test_revoked_transfer_does_not_send_another_chunk(tmp_path: Path) -> None:
    transfers = DiagnosticsTransfers(tmp_path)

    async def scenario() -> None:
        opened = False

        def check() -> None:
            if opened:
                raise HTTPException(401)

        async def send(message: Message) -> None:
            nonlocal opened
            assert message["type"] == "http.response.start"
            opened = True

        with pytest.raises(ClientDisconnect):
            await transfers.checked_response(lambda: b"zip", check)(_SCOPE, _receive, send)
        assert not list((tmp_path / BUNDLE_DIRECTORY).iterdir())

    asyncio.run(scenario())
