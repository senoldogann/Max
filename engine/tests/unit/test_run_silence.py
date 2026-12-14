"""The silence watch's exit paths (task 339 round-2 review).

The watch awaits the next provider event in a task of its own. Leaving
the watch — by silence, or by the run being cancelled — must neither
swallow an outer cancellation nor leave that task's exception
unretrieved.
"""

import asyncio
import gc
from collections.abc import AsyncIterator

import pytest

from maxd.agent.run_context import RunActivity
from maxd.api.run_silence import SilenceTimeout, watched_events
from maxd.providers.base import ProviderEvent, StreamEvent, TextDelta
from support.waits import HANG_GUARD_SECONDS

_LIMIT_SECONDS = 0.05


def _never() -> bool:
    return False


class _HangingStream:
    """A provider stream whose next event never arrives.

    Cancelling the wait for it starts a cleanup the test controls:
    ``cleanup_started`` is set, then the wait holds until ``release``
    before raising ``cleanup_error`` (or re-raising the cancellation).
    """

    def __init__(self, cleanup_error: Exception | None) -> None:
        self.cleanup_started = asyncio.Event()
        self.release = asyncio.Event()
        self._cleanup_error = cleanup_error

    def __aiter__(self) -> AsyncIterator[StreamEvent]:
        return self

    async def __anext__(self) -> StreamEvent:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cleanup_started.set()
            await self.release.wait()
            if self._cleanup_error is not None:
                raise self._cleanup_error from None
            raise
        raise AssertionError("the hanging stream produced an event")


async def _consume(stream: _HangingStream) -> list[ProviderEvent]:
    return [event async for event in watched_events(stream, RunActivity(), _never, _LIMIT_SECONDS)]


def test_an_outer_cancel_during_the_silence_exit_still_cancels_the_run() -> None:
    """Found in the task 339 round-2 review: the exit awaited the pending
    event under ``suppress(CancelledError)``, so cancelling the run while
    the silence timeout was unwinding was swallowed and the run ended
    with the timeout instead of as cancelled."""

    async def scenario() -> bool:
        stream = _HangingStream(None)
        run = asyncio.create_task(_consume(stream))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await stream.cleanup_started.wait()
        run.cancel()
        # Let the cancellation land while the stream cleanup still holds:
        # it must not wait for the cleanup to finish.
        for _ in range(10):
            await asyncio.sleep(0)
        cancelled_before_release = run.cancelled()
        stream.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await asyncio.wait({run})
        return cancelled_before_release and run.cancelled()

    assert asyncio.run(scenario())


def test_a_pending_failure_during_the_silence_exit_is_not_left_unretrieved() -> None:
    """Found in the task 339 round-2 review: the pending event's own
    failure while the silence timeout unwound either masked the timeout
    or was never retrieved. The timeout is the run's outcome; the
    stream's cleanup failure is read and logged, not left behind."""

    async def scenario() -> list[dict[str, object]]:
        unretrieved: list[dict[str, object]] = []
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _loop, context: unretrieved.append(context))
        stream = _HangingStream(ValueError("provider cleanup failed"))
        stream.release.set()
        with pytest.raises(SilenceTimeout):
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await _consume(stream)
        gc.collect()
        for _ in range(10):
            await asyncio.sleep(0)
        return unretrieved

    assert asyncio.run(scenario()) == []


def test_a_stream_that_ends_normally_logs_no_pending_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Task 339 round-2 review: reading the pending task's exception on
    the way out must not turn a stream that simply ended into a logged
    failure."""

    async def stream() -> AsyncIterator[StreamEvent]:
        yield TextDelta("done")

    async def scenario() -> list[ProviderEvent]:
        return [
            event async for event in watched_events(stream(), RunActivity(), _never, _LIMIT_SECONDS)
        ]

    with caplog.at_level("WARNING", logger="maxd.api.run_silence"):
        events = asyncio.run(scenario())
    assert events == [TextDelta("done")]
    assert caplog.records == []


def test_a_provider_failure_reaches_the_caller_and_is_not_logged_as_a_cleanup_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Task 339 round-3 review: a provider error went to the caller and
    was also logged on the way out as a pending-read failure, so one
    error was logged twice, the first time under the name of a cleanup
    failure."""

    async def stream() -> AsyncIterator[StreamEvent]:
        yield TextDelta("one")
        raise RuntimeError("provider failed")

    async def scenario() -> list[ProviderEvent]:
        return [
            event async for event in watched_events(stream(), RunActivity(), _never, _LIMIT_SECONDS)
        ]

    with (
        caplog.at_level("WARNING", logger="maxd.api.run_silence"),
        pytest.raises(RuntimeError, match="provider failed"),
    ):
        asyncio.run(scenario())
    assert caplog.records == []


def test_a_cancel_during_the_silence_exit_still_reads_the_pending_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Task 339 round-3 review: a cancellation landing while the exit
    waited for the pending read left before that read had ended, so the
    failure it ended with was never retrieved. It is read and logged
    whenever the read ends."""

    async def scenario() -> list[dict[str, object]]:
        unretrieved: list[dict[str, object]] = []
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _loop, context: unretrieved.append(context))
        stream = _HangingStream(ValueError("provider cleanup failed"))
        run = asyncio.create_task(_consume(stream))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await stream.cleanup_started.wait()
        run.cancel()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await asyncio.wait({run})
        assert run.cancelled()
        # Only now does the cleanup end, with its own failure.
        stream.release.set()
        for _ in range(10):
            await asyncio.sleep(0)
        del run
        gc.collect()
        for _ in range(10):
            await asyncio.sleep(0)
        return unretrieved

    with caplog.at_level("WARNING", logger="maxd.api.run_silence"):
        assert asyncio.run(scenario()) == []
    assert [record.message for record in caplog.records] == ["silence_watch_pending_failed"]
