"""Task 614: permit a private release only for the original, still-stopped child."""

import asyncio
from collections.abc import Coroutine
from dataclasses import replace

import pytest

from maxd.shell.pty_release import (
    LaunchBinding,
    LaunchGrant,
    NativeReadiness,
    ProcessIdentity,
    PtyRelease,
    PtyReleaseRefused,
    ReleaseState,
)
from support.waits import HANG_GUARD_SECONDS

_HELPER = ProcessIdentity(pid=101, started_us=900)
_CHILD = ProcessIdentity(pid=102, started_us=901)
_BINDING = LaunchBinding("run-a", _HELPER, _CHILD)
_NATIVE = NativeReadiness(
    _HELPER, _CHILD, parent_pid=101, session_pid=101, responsible_pid=102, stopped=True
)
_STATE = ReleaseState("run-a", 7, True, _NATIVE)
_GRANT = LaunchGrant(_BINDING, 7)


class _PrivateChannel:
    def __init__(self) -> None:
        self.signals = 0
        self.closes = 0

    def send_go(self) -> None:
        assert self.closes == 0
        self.signals += 1

    def close(self) -> None:
        self.closes += 1


async def _approved(binding: LaunchBinding) -> LaunchGrant:
    assert binding == _BINDING
    return _GRANT


def _run(coro: Coroutine[object, object, None]) -> None:
    async def bounded() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await coro

    asyncio.run(bounded())


def test_wrong_run_cannot_release_or_consume_the_one_shot_channel() -> None:
    async def scenario() -> None:
        channel = _PrivateChannel()
        release = PtyRelease(_BINDING, channel, expires=10, clock=lambda: 1)
        with pytest.raises(PtyReleaseRefused):
            await release.release("run-b", lambda: _STATE, _approved)
        assert not channel.signals and not channel.closes
        await release.release("run-a", lambda: _STATE, _approved)
        with pytest.raises(PtyReleaseRefused):
            await release.release("run-a", lambda: _STATE, _approved)
        assert (channel.signals, channel.closes) == (1, 1)

    _run(scenario())


@pytest.mark.parametrize(
    "after",
    [
        None,
        replace(_STATE, run_id="run-b"),
        replace(_STATE, policy_revision=8),
        replace(_STATE, taint_stored=False),
        replace(_STATE, native=replace(_NATIVE, helper=replace(_HELPER, started_us=1000))),
        replace(_STATE, native=replace(_NATIVE, child=replace(_CHILD, started_us=1000))),
        replace(_STATE, native=replace(_NATIVE, parent_pid=111)),
        replace(_STATE, native=replace(_NATIVE, responsible_pid=111)),
        replace(_STATE, native=replace(_NATIVE, session_pid=111)),
        replace(_STATE, native=replace(_NATIVE, stopped=False)),
    ],
)
def test_authorization_wait_cannot_release_changed_native_or_policy_state(
    after: ReleaseState | None,
) -> None:
    async def scenario() -> None:
        channel = _PrivateChannel()
        release = PtyRelease(_BINDING, channel, expires=10, clock=lambda: 1)
        observed: ReleaseState | None = _STATE

        async def grant(binding: LaunchBinding) -> LaunchGrant:
            nonlocal observed
            assert binding == _BINDING
            observed = after
            return _GRANT

        with pytest.raises(PtyReleaseRefused):
            await release.release("run-a", lambda: observed, grant)
        assert (channel.signals, channel.closes) == (0, 1)

    _run(scenario())


def test_expiry_and_cancel_close_without_sending_go() -> None:
    async def scenario() -> None:
        channel = _PrivateChannel()
        now = 1.0
        release = PtyRelease(_BINDING, channel, expires=10.0, clock=lambda: now)

        async def late(_binding: LaunchBinding) -> LaunchGrant:
            nonlocal now
            now = 10.0
            return _GRANT

        with pytest.raises(PtyReleaseRefused):
            await release.release("run-a", lambda: _STATE, late)
        assert (channel.signals, channel.closes) == (0, 1)

        second = _PrivateChannel()
        release = PtyRelease(_BINDING, second, expires=11.0, clock=lambda: now)

        async def cancelled(_binding: LaunchBinding) -> LaunchGrant:
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await release.release("run-a", lambda: _STATE, cancelled)
        assert (second.signals, second.closes) == (0, 1)

    _run(scenario())


def test_repeat_or_mismatched_grant_cannot_reopen_the_release_channel() -> None:
    async def scenario() -> None:
        channel = _PrivateChannel()
        release = PtyRelease(_BINDING, channel, expires=10, clock=lambda: 1)
        started, resume = asyncio.Event(), asyncio.Event()

        async def mismatched(_binding: LaunchBinding) -> LaunchGrant:
            started.set()
            await resume.wait()
            return replace(_GRANT, binding=replace(_BINDING, child=ProcessIdentity(111, 999)))

        active = asyncio.create_task(release.release("run-a", lambda: _STATE, mismatched))
        try:
            await started.wait()
            with pytest.raises(PtyReleaseRefused):
                await release.release("run-a", lambda: _STATE, _approved)
            assert not channel.signals and not channel.closes
        finally:
            resume.set()
            with pytest.raises(PtyReleaseRefused):
                await active
        assert (channel.signals, channel.closes) == (0, 1)

    _run(scenario())


def test_unready_child_does_not_even_request_an_approval() -> None:
    async def scenario() -> None:
        channel = _PrivateChannel()
        release = PtyRelease(_BINDING, channel, expires=10, clock=lambda: 1)

        async def should_not_ask(_binding: LaunchBinding) -> LaunchGrant:
            pytest.fail("unready child must not request approval")

        with pytest.raises(PtyReleaseRefused):
            await release.release(
                "run-a",
                lambda: replace(_STATE, native=replace(_NATIVE, stopped=False)),
                should_not_ask,
            )
        assert (channel.signals, channel.closes) == (0, 1)

    _run(scenario())
