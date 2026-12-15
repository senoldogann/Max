"""Who holds control of a run: the agent, or the owner through the live view.

A live-view connection takes control of a run for the owner and hands it
back. While the owner holds it, the run's input tools are refused, never
queued. Each hand-back counts as a release; a view is stamped with the
release count it was taken at, and an act on a view stamped before the
latest release is refused until the agent looks again.

The rules are pure functions over ``RunControl``; ``OwnerControl`` is the
in-memory board that the live route and the tool guards share.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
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


def owner_refusal(control: RunControl) -> str | None:
    """The tool error for an agent action while the owner holds control."""
    if holder(control) is Holder.AGENT:
        return None
    if control.help_request and not control.owners:
        return (
            f"error [{OWNER_HAS_CONTROL}]: This run is paused waiting for the owner "
            "to finish a step in the live view, so the action was not taken."
        )
    return (
        f"error [{OWNER_HAS_CONTROL}]: The owner has taken control of this run's live view, "
        "so the action was not taken. Do not retry it now. Wait until the owner hands "
        "control back, or ask the owner what to do."
    )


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


class OwnerControl:
    """The control state of every run the owner has taken over, in memory.

    A run that was never taken over has no entry and reads as
    ``AGENT_CONTROL``; its views need no stamps because there was no release.
    """

    def __init__(self) -> None:
        self._runs: dict[str, RunControl] = {}
        #: Woken with (run_id, request_id, status) when a help request
        #: ends: "continued" on the owner's hand-back, "stopped" when
        #: the run ends while it waits. Set by the help broker.
        self.on_help_end: Callable[[str, str, Literal["continued", "stopped"]], None] | None = None

    def get(self, run_id: str) -> RunControl:
        return self._runs.get(run_id, AGENT_CONTROL)

    def __contains__(self, run_id: str) -> bool:
        return run_id in self._runs

    def _set(self, run_id: str, control: RunControl) -> RunControl:
        if control == AGENT_CONTROL:
            self._runs.pop(run_id, None)
        else:
            self._runs[run_id] = control
        return control

    def take_over(self, run_id: str, owner: str, finish_step: bool = False) -> RunControl:
        control = self._set(run_id, taken_over(self.get(run_id), owner, finish_step))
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
        The refusal stores nothing, drops any entry the dead run still
        had, and answers ``AGENT_CONTROL``: the agent holds the run.
        Liveness is read again after the take, so a run that ended
        while the take was in flight is forgotten the same way instead
        of stranding its entry.
        """
        if not is_live(run_id):
            self.forget(run_id)
            logger.info(
                "owner_take_over_refused",
                extra={"run_id": run_id, "connection": owner},
            )
            return AGENT_CONTROL
        control = self.take_over(run_id, owner, finish_step)
        if not is_live(run_id):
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
        resolved = None
        if explicit and control.help_request and not control.owners:
            # Continue: the owner's explicit hand-back ends the help
            # wait, whether or not this connection held the run. The
            # release makes every earlier view stale, as a hand-back does.
            resolved = control.help_request
            extra = 0 if owner in before.owners else 1
            control = replace(control, help_request=None, releases=control.releases + extra)
        control = self._set(run_id, control)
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
        """The run ended; nothing acts for it any more. A help request
        still waiting ends as stopped, so its wait never hangs."""
        control = self._runs.pop(run_id, None)
        if control is not None and control.help_request and self.on_help_end is not None:
            self.on_help_end(run_id, control.help_request, "stopped")
