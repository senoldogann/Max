"""The approval card's parts for the agent's schedule writes (task 326).

The rows name the schedule's prompt, when it runs and how its risky
actions run, so the owner approves the whole schedule, not only its
words. The prompt is shown whole and exact, chunked across rows the way
a message's text is (review-524): nothing is cut, so nothing the
schedule will do hides past the card's edge. The mode row carries the
mode id, which the apps word. The card title names the action itself
(task 802): create or delete, whatever categories the step carries, so
a memory-tainted create card never asks as a memory edit. An action row
would repeat that title, so it is left out; the no-goal placeholder is
left out too, and an attached goal reads under its plain label.
"""

from dataclasses import dataclass

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.message_card import message_rows
from maxd.approvals.summary import clean_label
from maxd.approvals.types import ApprovalDetail, ApprovalTitleArgs, ApprovalTitleKey

#: The stored fields the card shows as rows of their own; the prompt, the
#: time and the zone already have theirs. Goal ID is mapped separately so
#: neither the raw field name nor the no-goal placeholder reaches the card.
_SAVED_FIELD_ROWS = frozenset({"Needs desktop"})
_NO_GOAL = "no goal"


@dataclass(frozen=True, slots=True)
class ScheduleCard:
    title_key: ApprovalTitleKey
    title_args: ApprovalTitleArgs
    rows: tuple[ApprovalDetail, ...]


def _saved_rows(target: ToolTarget) -> tuple[ApprovalDetail, ...]:
    rows: list[ApprovalDetail] = []
    for label, value in target.stored:
        cleaned = clean_label(value, 100)
        if label == "Goal ID":
            if cleaned and cleaned != _NO_GOAL:
                rows.append(ApprovalDetail("Goal", cleaned))
        elif label in _SAVED_FIELD_ROWS and cleaned:
            rows.append(ApprovalDetail(label, cleaned))
    return tuple(rows)


def schedule_card(target: ToolTarget) -> ScheduleCard:
    """The title and rows, without the category row the caller appends."""
    facts = target.schedule
    whole = facts.prompt if facts and facts.prompt else (target.name or "")
    rows = (
        ("When", clean_label(facts.when if facts else None, 100)),
        ("Risky actions", clean_label(facts.approval_mode if facts else None, 32)),
    )
    key: ApprovalTitleKey = (
        "schedule_delete" if target.action == "schedule_delete" else "schedule_create"
    )
    return ScheduleCard(
        key,
        ApprovalTitleArgs(goal=clean_label(whole, 100)),
        (
            *message_rows(whole, "Schedule"),
            *(ApprovalDetail(label, value) for label, value in rows if value),
            *_saved_rows(target),
        ),
    )
