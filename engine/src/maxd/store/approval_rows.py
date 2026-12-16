"""Approval row shapes and their mapping to the wire type.

Split from ``store/approvals.py`` so each file stays under the repo's
line limit; the store owns the transactions, this module owns how a
stored row reads back.
"""

import json
from typing import cast

from maxd.approvals.presentation import presentation_from_stored
from maxd.approvals.types import (
    Approval,
    ApprovalCategory,
    ApprovalStatus,
    DecidedCredentialKind,
    categories_of,
)
from maxd.json_types import JsonObject
from maxd.store.conversation_rows import LEGACY_SCHEDULED_TITLE
from maxd.store.conversation_text import display_title
from maxd.store.site_rules import stored_offer

COLUMNS = (
    "id, run_id, tool, category, categories_json, summary, status,"
    " created_at, decided_at, decided_by_device, decided_credential_kind"
)
#: The approval columns, in ``COLUMNS`` order.
ApprovalRow = tuple[
    str,
    str,
    str,
    ApprovalCategory,
    str,
    str,
    ApprovalStatus,
    str,
    str | None,
    int | None,
    DecidedCredentialKind | None,
]
#: A decided row plus its stored target, for the card presentation.
type DecideRow = tuple[*ApprovalRow, str]
#: One row of the list query, in select order: the approval columns, then
#: the run's conversation and schedule and the conversation's title and
#: first user message for its display title, then the stored target.
ListRow = tuple[*ApprovalRow, str, str | None, str | None, str | None, str]

LIST_QUERY = """
SELECT a.{columns},
       r.conversation_id, r.schedule_id, c.title,
       (SELECT text FROM messages WHERE conversation_id = r.conversation_id
        AND role = 'user' ORDER BY created_at ASC, id ASC LIMIT 1),
       a.target_json
FROM approvals a
JOIN runs r ON r.id = a.run_id
JOIN conversations c ON c.id = r.conversation_id
WHERE a.status IN ({placeholders})
ORDER BY a.created_at DESC, a.id DESC LIMIT ?
"""


def presentation_for(tool: str, category: ApprovalCategory, target_json: str):
    try:
        target: object = json.loads(target_json)
    except ValueError:
        target = {}
    stored = cast(JsonObject, target) if isinstance(target, dict) else {}
    return presentation_from_stored(tool, category, stored)


def stored_scope_offered(target_json: str) -> bool:
    """Whether the card offered a run grant (task 392), from its target."""
    try:
        target: object = json.loads(target_json)
    except ValueError:
        return False
    return isinstance(target, dict) and cast(JsonObject, target).get("scope_offered") is True


def stored_forced(target_json: str) -> bool:
    """Whether the card asks in every mode, Never ask included (task 830).

    An unreadable target fails closed: it counts as forced."""
    try:
        target: object = json.loads(target_json)
    except ValueError:
        return True
    return not isinstance(target, dict) or cast(JsonObject, target).get("forced") is True


def stored_categories(
    category: ApprovalCategory, categories_json: str
) -> tuple[ApprovalCategory, ...]:
    """The stored category set; unknown or malformed fails closed."""
    try:
        raw: object = json.loads(categories_json)
    except ValueError as error:
        raise ValueError("Unknown approval categories.") from error
    return categories_of(raw, category)


def _source_title(
    title: str | None, schedule_id: str | None, first_user_text: str | None
) -> str | None:
    """The display title of an approval's conversation.

    A scheduled run's conversation shows the schedule's prompt. The
    legacy ``Scheduled work`` a scheduled conversation used to carry
    reads as no title, as in the conversation list.
    """
    stored = None if schedule_id is not None and title == LEGACY_SCHEDULED_TITLE else title
    return display_title(stored, first_user_text)


def listed_approval(row: ListRow) -> Approval:
    (
        approval_id,
        run_id,
        tool,
        category,
        categories_json,
        summary,
        status,
        created_at,
        decided_at,
        decided_by_device,
        decided_credential_kind,
        conversation_id,
        schedule_id,
        title,
        first_user_text,
        target_json,
    ) = row
    presentation = presentation_for(tool, category, target_json)
    try:
        target: object = json.loads(target_json)
    except ValueError:
        target = {}
    offer = (
        stored_offer(tool, stored_categories(category, categories_json), cast(JsonObject, target))
        if isinstance(target, dict)
        else None
    )
    return Approval(
        approval_id,
        run_id,
        tool,
        category,
        summary,
        status,
        created_at,
        decided_at,
        decided_by_device,
        decided_credential_kind=decided_credential_kind,
        categories=stored_categories(category, categories_json),
        conversation_id=conversation_id,
        conversation_title=_source_title(title, schedule_id, first_user_text),
        schedule_id=schedule_id,
        title_key=presentation.title_key,
        title_args=presentation.title_args,
        icon=presentation.icon,
        details=presentation.details,
        full_text=presentation.full_text,
        always_allow_site=f"{offer.scheme}://{offer.host}" if offer is not None else None,
        scope_offered=stored_scope_offered(target_json),
    )
