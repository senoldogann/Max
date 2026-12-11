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
from dataclasses import dataclass, replace
from enum import StrEnum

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


AGENT_CONTROL = RunControl(frozenset(), 0, 0, 0)


def holder(control: RunControl) -> Holder:
    return Holder.OWNER if control.owners else Holder.AGENT


def taken_over(control: RunControl, owner: str) -> RunControl:
    """``owner`` (one live connection) now holds control too."""
    return replace(control, owners=control.owners | {owner})


def handed_back(control: RunControl, owner: str) -> RunControl:
    """``owner`` lets go; when it was the last one, the agent holds control again."""
    if owner not in control.owners:
        return control
    owners = control.owners - {owner}
    return replace(control, owners=owners, releases=control.releases + (0 if owners else 1))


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

    def get(self, run_id: str) -> RunControl:
        return self._runs.get(run_id, AGENT_CONTROL)

    def _set(self, run_id: str, control: RunControl) -> RunControl:
        if control == AGENT_CONTROL:
            self._runs.pop(run_id, None)
        else:
            self._runs[run_id] = control
        return control

    def take_over(self, run_id: str, owner: str) -> RunControl:
        control = self._set(run_id, taken_over(self.get(run_id), owner))
        logger.info("owner_took_control", extra={"run_id": run_id, "connection": owner})
        return control

    def hand_back(self, run_id: str, owner: str) -> RunControl:
        control = self._set(run_id, handed_back(self.get(run_id), owner))
        logger.info(
            "owner_handed_back_control",
            extra={"run_id": run_id, "connection": owner, "holder": holder(control).value},
        )
        return control

    def hand_back_all(self, owner: str) -> None:
        """A live connection ended: every run it held goes back to the agent."""
        for run_id in [run for run, control in self._runs.items() if owner in control.owners]:
            self.hand_back(run_id, owner)

    def viewed(self, run_id: str, surface: Surface, releases: int) -> None:
        self._set(run_id, viewed(self.get(run_id), surface, releases))

    def forget(self, run_id: str) -> None:
        """The run ended; nothing acts for it any more."""
        self._runs.pop(run_id, None)
