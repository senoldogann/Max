"""The approval card's parts for the agent's schedule writes (task 326).

The rows name the schedule's prompt, when it runs and how its risky
actions run, so the owner approves the whole schedule, not only its
words. The mode row carries the mode id, which the apps word. The title
is the category's generic question: a new title kind is a response enum
value older apps are not yet proven to read openly (the contract gate's
open-fields list), so schedule titles wait for a tag that lists
``title_key``.
"""

from dataclasses import dataclass

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalDetail, ApprovalTitleArgs, ApprovalTitleKey


@dataclass(frozen=True, slots=True)
class ScheduleCard:
    title_key: ApprovalTitleKey
    title_args: ApprovalTitleArgs
    rows: tuple[ApprovalDetail, ...]


def schedule_card(target: ToolTarget) -> ScheduleCard:
    """The title and rows, without the category row the caller appends."""
    prompt = clean_label(target.name, 100)
    facts = target.schedule
    rows = (
        ("Schedule", prompt),
        ("When", clean_label(facts.when if facts else None, 100)),
        ("Risky actions", clean_label(facts.approval_mode if facts else None, 32)),
        ("Action", clean_label(target.action, 32)),
    )
    return ScheduleCard(
        "generic",
        ApprovalTitleArgs(goal=prompt),
        tuple(ApprovalDetail(label, value) for label, value in rows if value),
    )
