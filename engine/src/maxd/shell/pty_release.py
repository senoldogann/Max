"""One-shot PTY release validation; no native observer or daemon registration here."""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ProcessIdentity:
    pid: int
    started_us: int


@dataclass(frozen=True, slots=True)
class LaunchBinding:
    run_id: str
    helper: ProcessIdentity
    child: ProcessIdentity


@dataclass(frozen=True, slots=True)
class NativeReadiness:
    """One trusted observation, never parsed from terminal output."""

    helper: ProcessIdentity
    child: ProcessIdentity
    parent_pid: int
    session_pid: int
    responsible_pid: int
    stopped: bool

    def matches(self, binding: LaunchBinding) -> bool:
        return (
            self.helper == binding.helper
            and self.child == binding.child
            and self.helper.pid > 0
            and self.child.pid > 0
            and self.child.pid != self.helper.pid
            and 0 < self.helper.started_us <= self.child.started_us
            and self.parent_pid == self.session_pid == self.helper.pid
            and self.responsible_pid == self.child.pid
            and self.stopped
        )


@dataclass(frozen=True, slots=True)
class ReleaseState:
    """The current live run, policy revision, stored taint and native proof."""

    run_id: str
    policy_revision: int
    taint_stored: bool
    native: NativeReadiness


@dataclass(frozen=True, slots=True)
class LaunchGrant:
    """An approved Run commands lease, for this exact pending launch only."""

    binding: LaunchBinding
    policy_revision: int


class ReleaseChannel(Protocol):
    """The helper's private, one-shot control endpoint; never the PTY."""

    def send_go(self) -> None: ...
    def close(self) -> None: ...


class PtyReleaseRefused(RuntimeError):
    """A pending terminal launch is not eligible for release."""


class PtyRelease:
    """Bind one release to a run, native identities and live approval.

    Called on one event loop. The native adapter must own the child and
    private channel, populate trusted observations and enforce its own
    timeout/reap. The final observation and send must not suspend here.
    """

    def __init__(
        self,
        binding: LaunchBinding,
        channel: ReleaseChannel,
        *,
        expires: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._binding = binding
        self._channel = channel
        self._expires = expires
        self._clock = clock
        self._attempted = False

    async def release(
        self,
        run_id: str,
        observe: Callable[[], ReleaseState | None],
        authorize: Callable[[LaunchBinding], Awaitable[LaunchGrant | None]],
    ) -> None:
        if run_id != self._binding.run_id or self._attempted:
            raise PtyReleaseRefused("This terminal launch cannot be released by this run.")
        self._attempted = True
        try:
            self._current(observe)
            grant = await authorize(self._binding)
            if grant is None or grant.binding != self._binding:
                raise PtyReleaseRefused("This terminal launch was not approved.")
            current = self._current(observe)
            if grant.policy_revision != current.policy_revision:
                raise PtyReleaseRefused("The command permission changed before terminal release.")
            self._channel.send_go()
        finally:
            # Even a cancelled waiter removes permission to keep waiting.
            self._channel.close()

    def _current(self, observe: Callable[[], ReleaseState | None]) -> ReleaseState:
        current = observe()
        if (
            not self._clock() < self._expires
            or current is None
            or current.run_id != self._binding.run_id
            or current.policy_revision < 0
            or not current.taint_stored
            or not current.native.matches(self._binding)
        ):
            raise PtyReleaseRefused("The terminal launch is no longer ready.")
        return current
