"""Task 658: one diagnostic export owns its slot through preparation and ASGI send."""

import asyncio
from pathlib import Path
from threading import Event

import pytest
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import Response
from starlette.types import Message, Scope

from maxd.diagnostics.download_files import BUNDLE_DIRECTORY
from maxd.diagnostics.transfer import DiagnosticsTransfers
from maxd.erase_generation import EraseGeneration

_SCOPE: Scope = {"type": "http", "asgi": {"spec_version": "2.4"}}


async def _receive() -> Message:
    return {"type": "http.disconnect"}


async def _allow() -> None:
    pass


async def _messages(response: Response) -> list[Message]:
    messages: list[Message] = []

    async def send(message: Message) -> None:
        messages.append(message)

    await response(_SCOPE, _receive, send)
    return messages


def test_a_failed_send_releases_the_slot_without_a_file(tmp_path: Path) -> None:
    transfers = DiagnosticsTransfers()

    async def scenario() -> None:
        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                waiting = await _messages(transfers.response(lambda: b"another", authorize=_allow))
                assert waiting[0]["status"] == 409
                assert b"diagnostic_export_busy" in waiting[1]["body"]
            else:
                raise OSError("receiver went away")

        with pytest.raises(ClientDisconnect):
            await transfers.response(lambda: b"zip", authorize=_allow)(_SCOPE, _receive, send)
        _assert_no_stage(tmp_path)
        recovered = await _messages(transfers.response(lambda: b"next zip", authorize=_allow))
        assert recovered[0]["status"] == 200 and recovered[1]["body"] == b"next zip"
        _assert_no_stage(tmp_path)

    asyncio.run(scenario())


_CHUNK = 64 * 1024
_DATA = b"S" * (_CHUNK * 2 + 1)


def _assert_no_stage(data_dir: Path) -> None:
    assert not (data_dir / BUNDLE_DIRECTORY).exists()


@pytest.mark.parametrize("when", ["before_build", "during_build"])
def test_a_stale_pairing_stops_before_exposing_any_bytes(tmp_path: Path, when: str) -> None:
    transfers = DiagnosticsTransfers()
    revoked = Event()
    built: list[bool] = []
    if when == "before_build":
        revoked.set()

    async def authorize() -> None:
        if revoked.is_set():
            raise HTTPException(401, detail="diagnostic_device_unavailable")

    def build() -> bytes:
        built.append(True)
        if when == "during_build":
            revoked.set()
        return _DATA

    async def scenario() -> None:
        sent: list[Message] = []

        async def send(message: Message) -> None:
            sent.append(message)

        with pytest.raises(HTTPException) as error:
            await transfers.response(build, authorize=authorize)(_SCOPE, _receive, send)
        assert error.value.status_code == 401
        assert not sent
        assert bool(built) == (when != "before_build")
        _assert_no_stage(tmp_path)

    asyncio.run(scenario())


@pytest.mark.parametrize("body_count", [0, 1])
@pytest.mark.parametrize("spec", ["2.3", "2.4"])
def test_revocation_after_headers_or_first_chunk_aborts_without_leaking_later_chunks(
    tmp_path: Path, body_count: int, spec: str
) -> None:
    transfers = DiagnosticsTransfers()

    async def scenario() -> None:
        bodies: list[bytes] = []
        revoked = False

        async def authorize() -> None:
            if revoked:
                raise HTTPException(401)

        async def send(message: Message) -> None:
            nonlocal revoked
            if message["type"] == "http.response.body":
                assert message["more_body"]
                bodies.append(bytes(message["body"]))
            if len(bodies) == body_count:
                revoked = True

        async def receive() -> Message:
            return await asyncio.Future[Message]()

        scope: Scope = {"type": "http", "asgi": {"spec_version": spec}}
        with pytest.raises(ClientDisconnect):
            await transfers.response(lambda: _DATA, authorize=authorize)(scope, receive, send)
        assert bodies == [_DATA[:_CHUNK]] * body_count
        _assert_no_stage(tmp_path)

    asyncio.run(scenario())


def test_erase_invalidates_a_prepared_response_even_after_the_gate_lowers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generation = EraseGeneration()
    monkeypatch.setattr("maxd.diagnostics.transfer.ERASE_GENERATION", generation)
    transfers = DiagnosticsTransfers()

    async def allow() -> None:
        pass  # The device is still valid, and the erase gate has already lowered.

    async def scenario() -> None:
        def must_not_build() -> bytes:
            pytest.fail("A response prepared before erase must not be built afterwards.")

        prepared = transfers.response(must_not_build, authorize=allow)
        generation.advance()
        with pytest.raises(HTTPException) as error:
            await _messages(prepared)
        assert error.value.status_code == 503
        _assert_no_stage(tmp_path)
        fresh = await _messages(transfers.response(lambda: b"fresh", authorize=allow))
        assert fresh[1]["body"] == b"fresh"
        _assert_no_stage(tmp_path)

    asyncio.run(scenario())


def test_a_cancelled_build_holds_its_lease_until_the_worker_exits(tmp_path: Path) -> None:
    transfers = DiagnosticsTransfers()

    async def allow() -> None:
        pass

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        started, returning = asyncio.Event(), asyncio.Event()
        allowed = Event()

        def build() -> bytes:
            loop.call_soon_threadsafe(started.set)
            if not allowed.wait(timeout=10):
                raise TimeoutError("test did not release the bundle worker")
            loop.call_soon_threadsafe(returning.set)
            return _DATA

        task = asyncio.create_task(_messages(transfers.response(build, authorize=allow)))
        try:
            await asyncio.wait_for(started.wait(), timeout=10)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            busy = await _messages(transfers.response(lambda: b"fresh", authorize=allow))
            assert busy[0]["status"] == 409
        finally:
            allowed.set()
        await asyncio.wait_for(returning.wait(), timeout=10)
        # Wait for the worker completion callback to release the lease, without ever staging.
        async with asyncio.timeout(10):
            while (await _messages(transfers.response(lambda: b"fresh", authorize=allow)))[0][
                "status"
            ] == 409:
                await asyncio.sleep(0)
        _assert_no_stage(tmp_path)

    asyncio.run(scenario())


def test_erase_during_backpressure_stops_after_the_one_already_checked_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generation = EraseGeneration()
    monkeypatch.setattr("maxd.diagnostics.transfer.ERASE_GENERATION", generation)
    transfers = DiagnosticsTransfers()

    async def scenario() -> None:
        offered, unblocked = asyncio.Event(), asyncio.Event()
        bodies: list[bytes] = []

        async def send(message: Message) -> None:
            if message["type"] == "http.response.body":
                offered.set()
                await unblocked.wait()
                bodies.append(bytes(message["body"]))

        response = transfers.response(lambda: _DATA, authorize=_allow)
        running = asyncio.create_task(response(_SCOPE, _receive, send))
        try:
            await asyncio.wait_for(offered.wait(), timeout=10)
            _assert_no_stage(tmp_path)
            generation.advance()
        finally:
            unblocked.set()
        with pytest.raises(ClientDisconnect):
            await running
        assert bodies == [_DATA[:_CHUNK]]
        _assert_no_stage(tmp_path)

    asyncio.run(scenario())


def test_over_limit_bytes_never_send_headers_or_stage_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transfers = DiagnosticsTransfers()
    monkeypatch.setattr("maxd.diagnostics.transfer._MAX_BYTES", 10)

    async def scenario() -> None:
        async def send(_: Message) -> None:
            pytest.fail("The rejected response sent headers or body bytes.")

        response = transfers.response(lambda: b"x" * 11, authorize=_allow)
        with pytest.raises(HTTPException) as error:
            await response(_SCOPE, _receive, send)
        assert error.value.status_code == 413
        _assert_no_stage(tmp_path)
        fresh = await _messages(transfers.response(lambda: b"ok", authorize=_allow))
        assert fresh[1]["body"] == b"ok"

    asyncio.run(scenario())
