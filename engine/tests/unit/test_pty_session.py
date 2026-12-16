"""Task 614: ownership and cleanup for an unregistered local PTY session."""

import asyncio
import os
import select
import tty

import pytest

from maxd.shell.pty_channel import PtyChannel
from maxd.shell.pty_session import PtySession, PtySessionUnavailable
from support.waits import HANG_GUARD_SECONDS


def test_only_the_live_owning_run_can_use_the_session() -> None:
    async def scenario() -> None:
        live = True

        async def stop() -> None:
            pass

        with PtyChannel.open() as channel:
            tty.setraw(channel.slave_fd)
            session = PtySession(channel, owner_run="run-a", live=lambda: live, stop=stop)
            with pytest.raises(PtySessionUnavailable):
                session.write("run-b", b"no")
            with pytest.raises(PtySessionUnavailable):
                session.read("run-b", 16)
            assert session.read("run-a", 16) is None
            assert session.write("run-a", b"yes") == 3
            assert select.select([channel.slave_fd], [], [], HANG_GUARD_SECONDS)[0]
            assert os.read(channel.slave_fd, 3) == b"yes"
            live = False
            with pytest.raises(PtySessionUnavailable):
                session.write("run-a", b"no")
            await session.close()
            with pytest.raises(PtySessionUnavailable):
                session.read("run-a", 16)

    asyncio.run(scenario())


def test_stop_survives_a_cancelled_waiter_and_then_closes_the_pty() -> None:
    async def scenario() -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        calls = 0

        with PtyChannel.open() as channel:
            master, slave = channel.master_fd, channel.slave_fd

            async def stop() -> None:
                nonlocal calls
                calls += 1
                for fd in (master, slave):
                    os.fstat(fd)
                entered.set()
                await release.wait()

            session = PtySession(channel, owner_run="run-a", live=lambda: True, stop=stop)
            caller = asyncio.create_task(session.close())
            try:
                await asyncio.wait_for(entered.wait(), HANG_GUARD_SECONDS)
                caller.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await caller
                with pytest.raises(PtySessionUnavailable):
                    session.write("run-a", b"no")
            finally:
                release.set()
                await asyncio.wait_for(session.close(), HANG_GUARD_SECONDS)
            await session.close()
            assert calls == 1
            for fd in (master, slave):
                with pytest.raises(OSError):
                    os.fstat(fd)

    asyncio.run(scenario())


def test_stop_errors_remain_visible_to_every_close_waiter() -> None:
    async def scenario() -> None:
        async def stop() -> None:
            raise OSError("fixture: stop did not finish")

        with PtyChannel.open() as channel:
            session = PtySession(channel, owner_run="run-a", live=lambda: True, stop=stop)
            for _ in range(2):
                with pytest.raises(OSError, match="stop did not finish"):
                    await session.close()

    asyncio.run(scenario())
