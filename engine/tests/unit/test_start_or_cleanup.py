"""Unit tests: a cancelled start never stalls its caller and never leaks its handle."""

import asyncio

import pytest

from maxd import teardown
from maxd.teardown import start_or_cleanup
from support.waits import HANG_GUARD_SECONDS


def test_a_start_that_never_answers_does_not_stall_the_cancelled_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found in the lead's review of task 724 slice 4: the cancelled
    caller waited for a start with no bound, so a Chrome launch or CDP
    call that never answers would have stalled Stop and shutdown. Past
    the grace the caller is cancelled at once, and the handle that
    arrives later is still released."""
    monkeypatch.setattr(teardown, "CANCELLED_START_GRACE_SECONDS", 0.0)

    async def run() -> None:
        entered, answer = asyncio.Event(), asyncio.Event()
        released: list[str] = []

        async def start() -> str:
            entered.set()
            await answer.wait()
            return "handle"

        async def cleanup(handle: str) -> None:
            released.append(handle)

        caller = asyncio.create_task(start_or_cleanup(start(), cleanup))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await entered.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await caller
        assert released == []
        answer.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not released or teardown._ORPHANS:  # pyright: ignore[reportPrivateUsage]
                await asyncio.sleep(0)
        assert released == ["handle"]

    asyncio.run(run())


def test_a_start_that_answers_within_the_grace_is_cleaned_before_the_cancel() -> None:
    """The ordinary case keeps its order: the handle is released before
    the caller sees its cancellation."""

    async def run() -> None:
        entered, answer = asyncio.Event(), asyncio.Event()
        released: list[str] = []

        async def start() -> str:
            entered.set()
            await answer.wait()
            return "handle"

        async def cleanup(handle: str) -> None:
            released.append(handle)

        caller = asyncio.create_task(start_or_cleanup(start(), cleanup))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await entered.wait()
        caller.cancel()
        await asyncio.sleep(0)
        answer.set()
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await caller
        assert released == ["handle"]

    asyncio.run(run())
