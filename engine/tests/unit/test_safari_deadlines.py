"""Task 755: stop Safari's owned helper, and bound the whole settle, not just its polls."""

import asyncio
import signal
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from maxd import teardown
from maxd.safari import desk, osascript
from maxd.safari.types import PlaceReply
from support.virtual_clock import LoopTime, run_on_virtual_clock
from support.waits import HANG_GUARD_SECONDS


@pytest.mark.parametrize("phase", ["spawn", "communicate", "timeout"])
def test_stop_reaps_only_the_script_helper(monkeypatch: pytest.MonkeyPatch, phase: str) -> None:
    """Audit 755: cancelling a Safari call left osascript running even after Stop."""

    async def run() -> None:
        entered, release = asyncio.Event(), asyncio.Event()
        argv = (sys.executable, "-I", "-c", "import signal; signal.pause()")
        child = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        communicate = child.communicate

        async def launch(*args: object, **kwargs: object) -> asyncio.subprocess.Process:
            if phase == "spawn":
                entered.set()
                await release.wait()
            return child

        async def exchange(data: bytes | None = None) -> tuple[bytes, bytes]:
            entered.set()
            return await communicate(data)

        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
        monkeypatch.setattr(child, "communicate", exchange)
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                if phase == "timeout":
                    monkeypatch.setattr(osascript, "CALL_TIMEOUT_S", 0.0)
                    with pytest.raises(osascript.SafariError) as error:
                        await osascript.run_safari_script("", ("front",))
                    assert error.value.code == "timeout"
                else:
                    call = asyncio.create_task(osascript.run_safari_script("", ("front",)))
                    await entered.wait()
                    call.cancel()
                    release.set()
                    asyncio.get_running_loop().call_soon(call.cancel)
                    with pytest.raises(asyncio.CancelledError):
                        await call
                assert child.returncode == -signal.SIGKILL
        finally:
            if child.returncode is None:
                child.kill()
                await communicate()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("first", "second", "probes", "elapsed"),
    [(10.0, 0.0, 1, 3.0), (2.875, 0.0, 1, 3.0), (2.5, 10.0, 2, 3.0), (0.0, 0.0, 2, 0.25)],
)
def test_settle_has_one_deadline(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    first: float,
    second: float,
    probes: int,
    elapsed: float,
) -> None:
    """Audit 755: a slow first read, final sleep or later read overran the three seconds."""
    monkeypatch.setattr(desk, "time", LoopTime)

    async def run() -> None:
        safari = desk.SafariDesk()
        calls = 0

        async def sample(*args: object) -> PlaceReply:
            nonlocal calls
            calls += 1
            await asyncio.sleep(first if calls == 1 else second)
            return PlaceReply(ok=True, ready="complete", text="sample")

        monkeypatch.setattr(safari, "place", sample)
        if first > desk.SETTLE_S:
            with pytest.raises(desk.SafariError) as error:
                await safari.settle("run", 30, lambda _: None)
            assert error.value.code == "timeout"
        else:
            last = await safari.settle("run", 30, lambda _: None)
            assert last.text == "sample"
        assert asyncio.get_running_loop().time() == elapsed
        assert calls == probes

    run_on_virtual_clock(run())
    assert "safari_settle_cleanup_overran" not in caplog.messages


def test_settle_tracks_a_late_spawn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 755: a withheld spawn keeps its cleanup after settle returns a timeout."""
    child = SimpleNamespace(returncode=None, kill=Mock(), communicate=AsyncMock())
    orphans = teardown._ORPHANS  # pyright: ignore[reportPrivateUsage]

    async def launch(*args: object, **kwargs: object) -> object:
        await asyncio.sleep(10)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    async def run() -> None:
        with pytest.raises(desk.SafariError) as error:
            await desk.SafariDesk().settle("run", 30, lambda _: None)
        assert error.value.code == "timeout" and asyncio.get_running_loop().time() == 8
        assert len(orphans) == 1
        child.kill.assert_not_called()
        await asyncio.sleep(3)  # The virtual clock delivers and cleans up the late handle at 10.
        child.kill.assert_called_once_with()
        child.communicate.assert_awaited_once_with()
        assert not orphans

    run_on_virtual_clock(run())
    records = [r for r in caplog.records if r.msg == "safari_settle_cleanup_overran"]
    assert [r.__dict__["duration_ms"] for r in records] == [8000]
