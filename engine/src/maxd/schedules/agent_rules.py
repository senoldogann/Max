"""What the agent may do with its own schedules (task 326), as pure rules.

The agent's schedule never runs with more freedom than the conversation
that made it: its approval mode is at most the lowest of the run's mode
and the conversation's current mode. And it may keep at most
``MAX_AGENT_SCHEDULES`` active schedules of its own: switched on and not
a one-off that has already fired.
"""

from maxd.schedules.models import ApprovalMode
from maxd.schedules.rules import MAX_AGENT_SCHEDULES

#: Higher means more freedom: Full Auto runs risky actions without asking.
_FREEDOM: dict[ApprovalMode, int] = {"ask_risky": 0, "full_auto": 1}


def mode_ceiling(modes: tuple[ApprovalMode, ...]) -> ApprovalMode:
    """The least free of ``modes``; Ask Risky when none is known."""
    return "full_auto" if modes and all(mode == "full_auto" for mode in modes) else "ask_risky"


def within_ceiling(requested: ApprovalMode, ceiling: ApprovalMode) -> bool:
    return _FREEDOM[requested] <= _FREEDOM[ceiling]


def agent_cap_reached(active: int) -> bool:
    """Whether one more active agent schedule would pass the cap."""
    return active >= MAX_AGENT_SCHEDULES


def ceiling_refusal(requested: ApprovalMode, ceiling: ApprovalMode) -> str:
    return (
        f"approval_mode {requested} is higher than this conversation's mode, {ceiling}. "
        f"A schedule you create can use {ceiling} at most."
    )


def cap_refusal() -> str:
    return (
        f"You already have {MAX_AGENT_SCHEDULES} active schedules you created, the cap. "
        "Delete one you no longer need with schedule_delete, or ask the owner to, "
        "before creating another."
    )
