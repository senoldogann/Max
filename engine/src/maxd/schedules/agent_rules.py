"""What the agent may do with its own schedules (task 326), as pure rules.

The agent's schedule always asks before risky actions: it is created in
Ask Risky mode, and a Full Auto one from the agent is refused whatever
the chat's mode (review-524). Only the owner's own route, with a device
proof, sets Full Auto. Its prompt is at most
``MAX_AGENT_SCHEDULE_PROMPT_CHARS`` characters, so the approval card can
show all of it. And the agent may keep at most ``MAX_AGENT_SCHEDULES``
active schedules of its own: switched on and not a one-off that has
already fired. That cap sits below the owner's enabled cap, so the agent
never fills it.
"""

from maxd.schedules.models import ApprovalMode
from maxd.schedules.rules import MAX_AGENT_SCHEDULES

#: The only approval mode an agent-created schedule may have.
AGENT_SCHEDULE_MODE: ApprovalMode = "ask_risky"
#: The longest prompt the agent may give a schedule; the card shows it whole.
MAX_AGENT_SCHEDULE_PROMPT_CHARS = 2000


def agent_mode_allowed(mode: ApprovalMode) -> bool:
    return mode == AGENT_SCHEDULE_MODE


def agent_cap_reached(active: int) -> bool:
    """Whether one more active agent schedule would pass the cap."""
    return active >= MAX_AGENT_SCHEDULES


def full_auto_refusal() -> str:
    return (
        "A schedule you create always uses approval_mode ask_risky, so its risky "
        "actions wait for the owner. Only the owner can switch a schedule to Full "
        "Auto, in the app. Nothing was created."
    )


def prompt_refusal(length: int) -> str:
    return (
        f"The prompt is {length} characters; a schedule you create holds at most "
        f"{MAX_AGENT_SCHEDULE_PROMPT_CHARS}, so the owner can read all of it on the "
        "approval card. Shorten it. Nothing was created."
    )


def cap_refusal() -> str:
    return (
        f"You already have {MAX_AGENT_SCHEDULES} active schedules you created, the cap. "
        "Delete one you no longer need with schedule_delete, or ask the owner to, "
        "before creating another."
    )
