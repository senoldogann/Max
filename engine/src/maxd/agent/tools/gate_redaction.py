"""Approval cards redacted through the run's filled secrets.

The summary, the details and the card the gate shows are built from the
target, which can carry a filled secret (a page echo, a field name).
Split out of ``approval_gate`` to keep it under the file limit.
"""

from dataclasses import replace

from maxd.agent.run_context import RunContext
from maxd.approvals.presentation import ApprovalPresentation
from maxd.approvals.types import ApprovalTitleArgs
from maxd.json_types import JsonObject


def redacted_presentation(
    run: RunContext, presentation: ApprovalPresentation
) -> ApprovalPresentation:
    """The card with the run's filled secrets redacted from its title args and rows."""
    redact = run.activity.redact
    args = presentation.title_args
    return replace(
        presentation,
        title_args=ApprovalTitleArgs(
            site=redact(args.site),
            app=redact(args.app),
            control=redact(args.control),
            goal=redact(args.goal),
            file=redact(args.file),
        ),
        details=tuple(
            replace(detail, value=redact(detail.value)) for detail in presentation.details
        ),
    )


def redacted_details(run: RunContext, details: JsonObject) -> JsonObject:
    """``details`` with every string (and every string in a list) redacted
    through the run's filled secrets."""
    redacted: JsonObject = {}
    for key, value in details.items():
        if isinstance(value, str):
            redacted[key] = run.activity.redact(value)
        elif isinstance(value, list):
            redacted[key] = [
                run.activity.redact(item) if isinstance(item, str) else item for item in value
            ]
        else:
            redacted[key] = value
    return redacted
