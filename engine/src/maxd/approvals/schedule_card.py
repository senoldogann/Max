"""The approval card's parts for the agent's schedule writes (task 326).

The rows name the schedule's prompt, when it runs and how its risky
actions run, so the owner approves the whole schedule, not only its
words. The prompt is shown whole and exact, chunked across rows the way
a message's text is (review-524): nothing is cut, so nothing the
schedule will do hides past the card's edge. The mode row carries the
mode id, which the apps word. The title is the category's generic
question: a new title kind is a response enum value older apps are not
yet proven to read openly (the contract gate's open-fields list), so
schedule titles wait for a tag that lists ``title_key``.
"""

from dataclasses import dataclass

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.message_card import message_rows
from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalDetail, ApprovalTitleArgs, ApprovalTitleKey

#: The stored fields of a new schedule the card shows as their own rows.
_EXTRA = frozenset({"Goal ID", "Needs desktop"})


@dataclass(frozen=True, slots=True)
class ScheduleCard:
    title_key: ApprovalTitleKey
    title_args: ApprovalTitleArgs
    rows: tuple[ApprovalDetail, ...]


def schedule_card(target: ToolTarget) -> ScheduleCard:
    """The title and rows, without the category row the caller appends."""
    facts = target.schedule
    whole = facts.prompt if facts and facts.prompt else (target.name or "")
    rows = (
        ("When", clean_label(facts.when if facts else None, 100)),
        ("Risky actions", clean_label(facts.approval_mode if facts else None, 32)),
        ("Action", clean_label(target.action, 32)),
        # The goal it attaches to and whether it needs the desktop: fields the
        # owner approves beside the prompt (PR #312 review). The prompt, the
        # time and the zone are already shown above.
        *((label, clean_label(value, 100)) for label, value in target.stored if label in _EXTRA),
    )
    return ScheduleCard(
        "generic",
        ApprovalTitleArgs(goal=clean_label(whole, 100)),
        (
            *message_rows(whole, "Schedule"),
            *(ApprovalDetail(label, value) for label, value in rows if value),
        ),
    )
