"""Who holds control of a run: the agent, or the owner through the live view.

A live-view connection takes control of a run for the owner and hands it
back. While the owner holds it, the run waits: every tool call of a held
run blocks in ``dispatch_tool`` (task 597) until the hand-back, and the
inner guards refuse input instantly so a call that reaches them mid-wait
or mid-dispatch stops instead of acting. Each hand-back counts as a
release; a view is stamped with the release count it was taken at, and an
act on a view stamped before the latest release is refused until the
agent looks again.

The rules are pure functions over ``RunControl``; ``OwnerControl`` is the
in-memory board that the live route and the tool guards share. The board
also wakes the waiters: a hand-back, a dropped connection, a run ending
(``forget``) and shutdown (``close``) all notify, and a waiter checks the
``ended`` state first, so a stopped run never reads as a hand-back.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from time import monotonic
from typing import Literal

from maxd.live.remote_input import NO_INPUT, InputEvent, InputTally, MouseButton, tally_after

logger = logging.getLogger(__name__)


class Holder(StrEnum):
    AGENT = "agent"
    OWNER = "owner"


class Surface(StrEnum):
    BROWSER = "browser"
    DESKTOP = "desktop"


#: Stable codes the model sees at the start of a refused tool result.
OWNER_HAS_CONTROL = "owner_has_control"
VIEW_BEFORE_RELEASE = "view_before_release"


@dataclass(frozen=True, slots=True)
class RunControl:
    #: The live connections holding control for the owner; none means the agent holds it.
    owners: frozenset[str]
    #: How many times control came back to the agent.
    releases: int
    #: The release count at which the latest browser view was taken.
    browser_view: int
    #: The release count at which the latest desktop view was taken.
    desktop_view: int
    #: The owner took control to finish the current step themselves.
    finish_step: bool = False
    #: What the owner's input did during this hold, as counts only
    #:: never what was typed.
    tally: InputTally = NO_INPUT
    #: The run ended (stopped, finished or shut down). Checked before the
    #: holder: ``forget`` clearing the owners must not read as a hand-back
    #: to a call that was waiting on this run (task 597).
    ended: bool = False
    #: When the current hold began, on the board's clock; ``None`` while
    #: the agent holds the run. The watchdog's hold ceiling counts from
    #: here, so a hold that began before a call waited still expires.
    held_since: float | None = None
    #: The pending owner-help request pausing this run (task 249), if any.
    #: While it waits the owner holds the run, connection or not.
    help_request: str | None = None


AGENT_CONTROL = RunControl(frozenset(), 0, 0, 0)


def holder(control: RunControl) -> Holder:
    return Holder.OWNER if control.owners or control.help_request else Holder.AGENT


def taken_over(control: RunControl, owner: str, finish_step: bool = False) -> RunControl:
    """``owner`` (one live connection) now holds control too.

    A hold that starts from the agent starts a fresh tally; a second
    connection joining a hold keeps the counts and the finish-step mark
    the hold already has.
    """
    if not control.owners:
        control = replace(control, finish_step=finish_step, tally=NO_INPUT)
    return replace(control, owners=control.owners | {owner})


def handed_back(control: RunControl, owner: str) -> RunControl:
    """``owner`` lets go; when it was the last one, the agent holds control again."""
    if owner not in control.owners:
        return control
    owners = control.owners - {owner}
    if owners:
        return replace(control, owners=owners)
    # The agent holds it again and continues from the page as the owner
    # left it: the release makes every earlier view stale, so the next
    # act needs a fresh look. The tally stays readable until the next
    # hold resets it; the finish-step mark ends with the hold.
    return replace(control, owners=owners, releases=control.releases + 1, finish_step=False)


def viewed(control: RunControl, surface: Surface, releases: int) -> RunControl:
    """Record a view of ``surface`` that started at release count ``releases``."""
    match surface:
        case Surface.BROWSER:
            return replace(control, browser_view=max(control.browser_view, releases))
        case Surface.DESKTOP:
            return replace(control, desktop_view=max(control.desktop_view, releases))


#: The tool error for an agent action while the owner holds control. It
#: tells the model to repeat the call (which waits again), never to ask
#: the owner: asking ends the run the owner asked to pause (task 597).
OWNER_REFUSAL = (
    f"error [{OWNER_HAS_CONTROL}]: The owner has taken control of this run's live view, "
    "so the action did not finish. Repeat the call; do not answer, ask or finish "
    "while the owner holds control."
)


#: The same refusal when the hold is on another run and the tool acts on
#: the shared profile (an extension load or remove, task 597).
CROSS_OWNER_REFUSAL = (
    f"error [{OWNER_HAS_CONTROL}]: The owner has taken control of another run's live "
    "view, so the shared browser was not changed. Repeat the call; do not answer, "
    "ask or finish while the owner holds control."
)


def owner_refusal(control: RunControl) -> str | None:
    """The tool error for an agent action while the owner holds control."""
    if holder(control) is Holder.AGENT:
        return None
    if control.help_request and not control.owners:
        return (
            f"error [{OWNER_HAS_CONTROL}]: This run is paused waiting for the owner "
            "to finish a step in the live view, so the action was not taken."
        )
    return OWNER_REFUSAL


def stale_view_refusal(control: RunControl, surface: Surface) -> str | None:
    """The tool error for an act whose target came from a view taken before the last release."""
    stamp = control.browser_view if surface is Surface.BROWSER else control.desktop_view
    if stamp >= control.releases:
        return None
    look = "browser_look" if surface is Surface.BROWSER else "desktop_look"
    return (
        f"error [{VIEW_BEFORE_RELEASE}]: The owner had control after your last view and may "
        f"have changed what is on screen, so the action was not taken. Call {look} and act "
        "on the new view."
    )


#: Ended runs kept as tombstones so a waiter woken by ``forget`` still
#: reads ``ended``. Past this many entries the oldest ended runs nobody
#: waits on are dropped; a run someone waits on is never dropped.
_ENDED_KEPT = 4096


class OwnerControl:
    """The control state of every run the owner has taken over, in memory.

    A run that was never taken over has no entry and reads as
    ``AGENT_CONTROL``; its views need no stamps because there was no release.

    Waiters (a held run's tool call in ``dispatch_tool``, its watchdog)
    sleep on ``wait_change`` and re-read the state when it returns. Every
    change of who holds a run, a run ending and ``close`` bump the
    generation and wake them all; a waiter that captured the generation
    before reading the state cannot miss a change that lands between its
    read and its wait. ``clock`` is the one time source for hold starts
    and wait deadlines, so tests can run the board on a virtual clock.
    """

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._runs: dict[str, RunControl] = {}
        self._generation = 0
        self._waiters: set[asyncio.Future[None]] = set()
        self._waiting_on: dict[str, int] = {}
        self._closed = False
        #: Woken with (run_id, request_id, status) when a help request
        #: ends: "continued" on the owner's hand-back, "stopped" when
        #: the run ends while it waits. Set by the help broker.
        self.on_help_end: Callable[[str, str, Literal["continued", "stopped"]], None] | None = None

    def now(self) -> float:
        return self._clock()

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def closed(self) -> bool:
        return self._closed

    def get(self, run_id: str) -> RunControl:
        return self._runs.get(run_id, AGENT_CONTROL)

    def any_held(self) -> bool:
        """Whether the owner holds any run (the cross-run extension rule)."""
        return any(control.owners for control in self._runs.values())

    def __contains__(self, run_id: str) -> bool:
        """Whether the run has a live entry; an ``ended`` tombstone is not one."""
        control = self._runs.get(run_id)
        return control is not None and not control.ended

    def _set(self, run_id: str, control: RunControl) -> RunControl:
        if control == AGENT_CONTROL:
            self._runs.pop(run_id, None)
        else:
            self._runs[run_id] = control
        return control

    def _notify(self) -> None:
        self._generation += 1
        waiters, self._waiters = self._waiters, set()
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)

    async def wait_change(
        self, generation: int, deadline: float, run_id: str | None = None
    ) -> None:
        """Sleep until the board changes past ``generation`` or ``deadline``.

        ``deadline`` is on the board's clock. ``run_id`` names the run the
        caller waits on, so its ended tombstone is kept while it waits.
        Returns at once when the board already changed or is closed.
        """
        if self._closed or generation != self._generation:
            return
        timeout = deadline - self.now()
        if timeout <= 0:
            return
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._waiters.add(waiter)
        if run_id is not None:
            self._waiting_on[run_id] = self._waiting_on.get(run_id, 0) + 1
        try:
            await asyncio.wait_for(waiter, timeout)
        except TimeoutError:
            pass
        finally:
            self._waiters.discard(waiter)
            if run_id is not None:
                left = self._waiting_on.get(run_id, 1) - 1
                if left > 0:
                    self._waiting_on[run_id] = left
                else:
                    self._waiting_on.pop(run_id, None)

    async def wait_until_free(self, run_id: str) -> None:
        """Wait out a hold on ``run_id`` with no slice of its own.

        For work with no model call to return through (a scheduled
        replay before the provider turn): the watchdog's hold ceiling
        ends a forgotten hold, which wakes this through ``forget``.
        """
        while True:
            generation = self._generation
            state = self.get(run_id)
            if self._closed or state.ended or not state.owners:
                return
            await self.wait_change(generation, self.now() + 3600, run_id)

    def take_over(self, run_id: str, owner: str, finish_step: bool = False) -> RunControl:
        before = self.get(run_id)
        if self._closed or before.ended:
            # A stopped run never comes back under owner control; the live
            # route answers with the holder this returns (the agent).
            return before
        control = taken_over(before, owner, finish_step)
        if not before.owners:
            control = replace(control, held_since=self.now())
        control = self._set(run_id, control)
        if control != before:
            self._notify()
        logger.info(
            "owner_took_control",
            extra={"run_id": run_id, "connection": owner, "finish_step": finish_step},
        )
        return control

    def take_over_if_live(
        self,
        run_id: str,
        owner: str,
        finish_step: bool,
        is_live: Callable[[str], bool],
    ) -> RunControl:
        """Take over only a run that is still live; refuse any other.

        A finished run, or a made-up id, has nothing to take over, and
        storing it would leave a board entry no run end ever forgets.
        The refusal stores nothing, retires any entry the dead run still
        had (it reads as ended), and answers ``AGENT_CONTROL``: the agent holds the run.
        Liveness is read again after the take, so a run that ended
        while the take was in flight is forgotten the same way instead
        of stranding its entry.
        """
        if not is_live(run_id):
            if run_id in self:
                self.forget(run_id)
            logger.info(
                "owner_take_over_refused",
                extra={"run_id": run_id, "connection": owner},
            )
            return AGENT_CONTROL
        control = self.take_over(run_id, owner, finish_step)
        if not is_live(run_id):
            if run_id in self:
                self.forget(run_id)
            return AGENT_CONTROL
        return control

    def record_input(
        self, run_id: str, owner: str, events: Sequence[InputEvent]
    ) -> InputTally | None:
        """Count one input batch from ``owner`` in the hold's tally.

        ``None`` when this connection does not hold the run: input is
        accepted only from a connection that holds it, and a refused
        batch counts nothing. The batch is counted before it is sent to
        the page, since what is sent may be done; only the counts are
        kept, never the events.
        """
        control = self.get(run_id)
        if owner not in control.owners:
            return None
        tally = tally_after(control.tally, events)
        self._set(run_id, replace(control, tally=tally))
        return tally

    def request_help(self, run_id: str, request_id: str) -> bool:
        """Pause ``run_id`` under the owner-holder state for one help
        request; False when one already waits. The owner finishes the
        current step themselves, as with ``finish_step``."""
        control = self.get(run_id)
        if control.help_request is not None:
            return False
        if not control.owners:
            control = replace(control, tally=NO_INPUT)
        self._set(run_id, replace(control, help_request=request_id, finish_step=True))
        logger.info("owner_help_requested", extra={"run_id": run_id})
        return True

    def clear_help(self, run_id: str, request_id: str) -> None:
        """Drop a help request without waking it (its wait was cancelled)."""
        control = self.get(run_id)
        if control.help_request == request_id:
            self._set(
                run_id,
                replace(control, help_request=None, releases=control.releases + 1),
            )

    def hand_back(self, run_id: str, owner: str, *, explicit: bool = True) -> RunControl:
        before = self.get(run_id)
        control = handed_back(before, owner)
        if before.owners and not control.owners:
            control = replace(control, held_since=None)
        resolved = None
        if explicit and control.help_request and not control.owners:
            # Continue: the owner's explicit hand-back ends the help
            # wait, whether or not this connection held the run. The
            # release makes every earlier view stale, as a hand-back does.
            resolved = control.help_request
            extra = 0 if owner in before.owners else 1
            control = replace(control, help_request=None, releases=control.releases + extra)
        control = self._set(run_id, control)
        if control != before:
            self._notify()
        if resolved is not None and self.on_help_end is not None:
            self.on_help_end(run_id, resolved, "continued")
        # Counts only: what the owner typed is never logged.
        logger.info(
            "owner_handed_back_control",
            extra={
                "run_id": run_id,
                "connection": owner,
                "holder": holder(control).value,
                "clicks": control.tally.clicks,
                "scrolls": control.tally.scrolls,
                "typed": control.tally.typed,
            },
        )
        return control

    def hand_back_all(self, owner: str) -> list[tuple[str, frozenset[MouseButton]]]:
        """A live connection ended: every run it held goes back to the agent.

        Returns the runs whose hold ended with buttons still down, so
        the caller can let go of them on the page.
        """
        released: list[tuple[str, frozenset[MouseButton]]] = []
        for run_id in [run for run, control in self._runs.items() if owner in control.owners]:
            control = self.hand_back(run_id, owner, explicit=False)
            if not control.owners and control.tally.buttons_down:
                released.append((run_id, control.tally.buttons_down))
        return released

    def viewed(self, run_id: str, surface: Surface, releases: int) -> None:
        self._set(run_id, viewed(self.get(run_id), surface, releases))

    def forget(self, run_id: str) -> None:
        """The run ended; nothing acts for it any more.

        The entry stays as an ``ended`` tombstone (owners cleared) and
        waiters wake: a call that was waiting on the hold must read
        ``ended``, not a hand-back, and never run its tool (task 597). A
        help request still waiting ends as stopped, so its wait never
        hangs.
        """
        before = self.get(run_id)
        self._set(
            run_id,
            replace(
                before,
                owners=frozenset(),
                held_since=None,
                finish_step=False,
                help_request=None,
                ended=True,
            ),
        )
        if before.help_request and self.on_help_end is not None:
            self.on_help_end(run_id, before.help_request, "stopped")
        self._notify()
        self._prune_ended()

    def close(self) -> None:
        """Shutdown: wake every waiter; nothing waits on a hold again."""
        if self._closed:
            return
        self._closed = True
        self._notify()

    def _prune_ended(self) -> None:
        if len(self._runs) <= _ENDED_KEPT:
            return
        for run_id in list(self._runs):
            if len(self._runs) <= _ENDED_KEPT:
                return
            if self._runs[run_id].ended and run_id not in self._waiting_on:
                del self._runs[run_id]
